"""BYOK (Bring Your Own Key) AI Agent runner and Local CLI/MCP bridge for justforcoder.

Supports OpenAI / OpenAI-compatible (OpenRouter, DeepSeek, Groq, Ollama, LM Studio),
Anthropic (Claude), and Google Gemini APIs using `httpx` with native tool calling
bound directly to justforcoder's cross-stack analyzer, blast radius, twin detector,
and project-scoped file editor.

Security guarantees:
- User API keys are passed per-request and NEVER written to disk or audit logs.
- File reads/writes are strictly confined to the active project root (`.git` blocked).
- Shell check commands always require explicit user approval via a separate endpoint.
"""
from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import httpx

from engine.analyzer import Analysis
from engine.cache import AnalysisCache
from engine.util import MAX_FILE_BYTES, is_env_file, read_text, rel

MAX_TOOL_ROUNDS = 6
MAX_TOOL_OUTPUT_CHARS = 14_000

SYSTEM_PROMPT = (
    "You are the built-in coding and architecture agent inside `justforcoder`, a cross-stack "
    "blast radius, AST diagnostics, and structural twin studio.\n"
    "Always inspect the project using your `justforcoder` tools before proposing or making changes:\n"
    "1. Use `jfu_scan_summary` or `jfu_diagnostics` to inspect current syntax errors, broken API contracts, "
    "missing .env keys, and warnings.\n"
    "2. Before editing a symbol, route, table, or file, call `jfu_blast_radius` and `jfu_find_twins` so you "
    "do not break downstream callers or leave structural twins out of sync.\n"
    "3. Use `read_file` to inspect exact source code before calling `write_file`.\n"
    "4. After writing changes, inspect the post-edit `justforcoder` verification result (or run a test command "
    "with `request_check_command`) and report clearly what changed and whether diagnostics improved.\n"
    "Respond concisely in the same language the user writes in (Turkish or English)."
)

AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "name": "jfu_scan_summary",
        "description": "Get full architecture summary: node/edge counts, warnings, syntax error files, hotspots, and clone counts.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "jfu_diagnostics",
        "description": "List all current project diagnostics: syntax errors per file, broken API contracts, missing/unused .env keys, circular imports.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "jfu_blast_radius",
        "description": "Compute cross-stack blast radius and forgotten structural twins for a symbol, file path, route ('GET /api/...'), table/column, or env key.",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Node ID, function name, file path, route, table.column, or env key."},
            },
            "required": ["target"],
        },
    },
    {
        "name": "jfu_find_twins",
        "description": "List structural & cross-language AST code clones (twins) across the project.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "jfu_list_files",
        "description": "List all source files currently analyzed in the active project.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "read_file",
        "description": "Read a source file inside the active project directory.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project-relative file path (e.g. 'backend/main.py')."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": (
            "Write or update a file inside the active project directory. In approval mode this queues a reviewable "
            "edit card for the user; in auto-apply mode it writes to disk and immediately re-runs justforcoder analysis."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project-relative file path to write or update."},
                "content": {"type": "string", "description": "Complete updated file contents."},
                "summary": {"type": "string", "description": "Short human-readable summary of what changed."},
            },
            "required": ["path", "content", "summary"],
        },
    },
    {
        "name": "request_check_command",
        "description": "Request user approval to run a verification/test command (e.g. 'pytest -v', 'npm test', 'cargo check') in the project root.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Test or build verification command to run."},
                "reason": {"type": "string", "description": "Why this command should be run."},
            },
            "required": ["command", "reason"],
        },
    },
]

LOCAL_CLI_PRESETS: dict[str, dict[str, Any]] = {
    "claude": {
        "label": "Claude Code CLI",
        "binary": "claude",
        "args_template": ["-p", "{prompt}"],
        "mcp_snippet": "claude mcp add justforcoder -- jfu mcp \"{root}\"",
    },
    "codex": {
        "label": "OpenAI Codex CLI",
        "binary": "codex",
        "args_template": ["exec", "{prompt}"],
        "mcp_snippet": "codex mcp add justforcoder -- jfu mcp \"{root}\"",
    },
    "gemini": {
        "label": "Gemini CLI",
        "binary": "gemini",
        "args_template": ["-p", "{prompt}"],
        "mcp_snippet": "gemini mcp add justforcoder jfu mcp \"{root}\"",
    },
    "agy": {
        "label": "Antigravity CLI (agy)",
        "binary": "agy",
        "args_template": ["-p", "{prompt}"],
        "mcp_snippet": "agy mcp add justforcoder -- jfu mcp \"{root}\"",
    },
}


def resolve_safe_project_path(root: Path, rel_path: str) -> Path:
    root_resolved = root.resolve()
    cleaned = rel_path.strip().replace("\\", "/").lstrip("/")
    if not cleaned or "/.git/" in f"/{cleaned}/" or cleaned.startswith(".git/") or cleaned == ".git":
        raise ValueError("Invalid or restricted file path")
    target = (root_resolved / cleaned).resolve()
    if target == root_resolved or not target.is_relative_to(root_resolved):
        raise ValueError("File path escapes active project root")
    return target


def write_project_file_and_rescan(
    root: Path,
    rel_path: str,
    content: str,
    cache: AnalysisCache,
) -> tuple[str, Analysis]:
    target = resolve_safe_project_path(root, rel_path)
    if is_env_file(target.name):
        raise ValueError("Modifying .env files via AI agent is blocked for safety")
    raw_text = content.replace("\r\n", "\n")
    encoded = raw_text.encode("utf-8")
    if len(encoded) > MAX_FILE_BYTES:
        raise ValueError("File exceeds 1 MB limit")
    use_crlf = False
    if target.is_file():
        try:
            use_crlf = b"\r\n" in target.read_bytes()
        except OSError:
            use_crlf = False
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
    final_bytes = (raw_text.replace("\n", "\r\n") if use_crlf else raw_text).encode("utf-8")
    root_resolved = root.resolve()
    with cache.lock_for(root_resolved):
        target.write_bytes(final_bytes)
    fresh = cache.get(root_resolved, force=True)
    return rel(root_resolved, target), fresh


def _make_preview_diff(old_text: str, new_text: str) -> str:
    import difflib

    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    diff = list(difflib.unified_diff(old_lines, new_lines, fromfile="before", tofile="after", lineterm="", n=2))
    if not diff:
        return "(no changes)"
    return "\n".join(diff[:80])


def _truncate(text: str, limit: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... (truncated)"


class _ToolExecutor:
    def __init__(self, root: Path, cache: AnalysisCache, auto_apply: bool) -> None:
        self.root = root.resolve()
        self.cache = cache
        self.auto_apply = auto_apply
        self.tool_trace: list[dict[str, Any]] = []
        self.pending_edits: list[dict[str, Any]] = []
        self.pending_commands: list[dict[str, Any]] = []
        self.reanalyzed = False

    def execute(self, name: str, args: dict[str, Any]) -> str:
        try:
            res = self._run_tool(name, args)
            self.tool_trace.append({"tool": name, "ok": True, "summary": _summarize_tool_call(name, args)})
            return _truncate(res)
        except Exception as e:
            err = f"Tool error ({name}): {e}"
            self.tool_trace.append({"tool": name, "ok": False, "summary": f"{name}: {e}"})
            return err

    def _run_tool(self, name: str, args: dict[str, Any]) -> str:
        a = self.cache.get(self.root)
        if name == "jfu_scan_summary":
            payload = {
                "root": self.root.name,
                "stats": a.stats(),
                "hotspots": a.hotspots(10),
                "warnings_count": len(a.graph.warnings),
                "clones_count": len(a.graph.clones),
            }
            return json.dumps(payload, indent=2, ensure_ascii=False)

        if name == "jfu_diagnostics":
            syn_errors = [
                {"file": rp, "errors": [{"line": ln, "message": msg} for ln, msg in f.syntax_errors]}
                for rp, f in a.facts.items()
                if f.has_syntax_error
            ]
            payload = {
                "syntax_errors": syn_errors,
                "warnings": [w.to_dict() for w in a.graph.warnings[:40]],
                "clones_count": len(a.graph.clones),
            }
            return json.dumps(payload, indent=2, ensure_ascii=False)

        if name == "jfu_blast_radius":
            target_q = str(args.get("target", "")).strip()
            matches = a.find(target_q)
            if not matches:
                return json.dumps({"error": f"No node matched '{target_q}'."})
            exact = [m for m in matches if m.label == target_q]
            chosen = exact[0] if len(exact) == 1 else matches[0]
            return json.dumps(a.impact(chosen.id), indent=2, ensure_ascii=False)

        if name == "jfu_find_twins":
            clones = [c.to_dict() for c in a.graph.clones[:30]]
            return json.dumps(clones, indent=2, ensure_ascii=False)

        if name == "jfu_list_files":
            files = [{"path": rp, "lang": f.lang, "has_syntax_error": f.has_syntax_error} for rp, f in sorted(a.facts.items())]
            return json.dumps(files[:200], indent=2, ensure_ascii=False)

        if name == "read_file":
            rel_p = str(args.get("path", "")).strip()
            target = resolve_safe_project_path(self.root, rel_p)
            if is_env_file(target.name):
                return "Reading .env file contents is blocked for security."
            if not target.is_file():
                return f"File not found: {rel_p}"
            if target.stat().st_size > MAX_FILE_BYTES:
                return f"File exceeds 1 MB limit: {rel_p}"
            return read_text(target)

        if name == "write_file":
            rel_p = str(args.get("path", "")).strip()
            content = str(args.get("content", ""))
            summary = str(args.get("summary", "Update file")).strip() or "Update file"
            target = resolve_safe_project_path(self.root, rel_p)
            if is_env_file(target.name):
                return "Modifying .env files is blocked for security."
            old_text = read_text(target) if target.is_file() else ""
            diff_preview = _make_preview_diff(old_text, content)
            if self.auto_apply:
                saved_path, fresh = write_project_file_and_rescan(self.root, rel_p, content, self.cache)
                self.reanalyzed = True
                syn_count = sum(1 for f in fresh.facts.values() if f.has_syntax_error)
                return json.dumps(
                    {
                        "applied": True,
                        "path": saved_path,
                        "summary": summary,
                        "post_edit_stats": fresh.stats(),
                        "syntax_error_files": syn_count,
                        "warnings_count": len(fresh.graph.warnings),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            edit_id = f"edit_{uuid.uuid4().hex[:8]}"
            self.pending_edits.append(
                {
                    "id": edit_id,
                    "path": rel_p.lstrip("/"),
                    "summary": summary,
                    "content": content,
                    "diff": diff_preview,
                    "is_new": not target.is_file(),
                }
            )
            return json.dumps(
                {
                    "queued_for_user_approval": True,
                    "edit_id": edit_id,
                    "path": rel_p,
                    "note": "Edit card queued in UI for user approval. Explain what you proposed so the user can click Apply.",
                },
                ensure_ascii=False,
            )

        if name == "request_check_command":
            cmd = str(args.get("command", "")).strip()
            reason = str(args.get("reason", "")).strip()
            if not cmd:
                return "Empty command."
            cmd_id = f"cmd_{uuid.uuid4().hex[:8]}"
            self.pending_commands.append({"id": cmd_id, "command": cmd, "reason": reason})
            return json.dumps(
                {
                    "queued_for_user_approval": True,
                    "command_id": cmd_id,
                    "command": cmd,
                    "note": "Command approval card queued in UI. Tell the user they can click Run to verify.",
                },
                ensure_ascii=False,
            )

        return f"Unknown tool: {name}"


def _summarize_tool_call(name: str, args: dict[str, Any]) -> str:
    if name == "jfu_blast_radius":
        return f"jfu_blast_radius({args.get('target', '')})"
    if name in ("read_file", "write_file"):
        return f"{name}({args.get('path', '')})"
    if name == "request_check_command":
        return f"check({args.get('command', '')})"
    return name


def _run_openai_loop(
    *,
    api_key: str,
    model: str,
    base_url: str,
    messages: list[dict[str, str]],
    executor: _ToolExecutor,
) -> str:
    endpoint = (base_url.strip().rstrip("/") or "https://api.openai.com/v1") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    oai_tools = [
        {"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
        for t in AGENT_TOOLS
    ]
    conv: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for m in messages[-20:]:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            conv.append({"role": m["role"], "content": str(m["content"])})

    with httpx.Client(timeout=60.0) as client:
        for _ in range(MAX_TOOL_ROUNDS):
            body = {"model": model, "messages": conv, "tools": oai_tools, "tool_choice": "auto"}
            r = client.post(endpoint, headers=headers, json=body)
            if r.status_code >= 400:
                detail = r.text[:400]
                raise RuntimeError(f"OpenAI-compatible API error {r.status_code}: {detail}")
            data = r.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                return str(msg.get("content") or "").strip() or "(Empty response)"
            conv.append({"role": "assistant", "content": msg.get("content"), "tool_calls": tool_calls})
            for tc in tool_calls:
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    parsed_args = {}
                result_str = executor.execute(tname, parsed_args)
                conv.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": result_str})

    return "Tool loop reached maximum steps; review the executed tool trace and pending proposals."


def _run_anthropic_loop(
    *,
    api_key: str,
    model: str,
    base_url: str,
    messages: list[dict[str, str]],
    executor: _ToolExecutor,
) -> str:
    if not api_key.strip():
        raise ValueError("Anthropic API key is required.")
    endpoint = (base_url.strip().rstrip("/") or "https://api.anthropic.com") + "/v1/messages"
    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key.strip(),
        "anthropic-version": "2023-06-01",
    }
    anth_tools = [
        {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
        for t in AGENT_TOOLS
    ]
    conv: list[dict[str, Any]] = [
        {"role": m["role"], "content": str(m["content"])}
        for m in messages[-20:]
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]

    with httpx.Client(timeout=60.0) as client:
        for _ in range(MAX_TOOL_ROUNDS):
            body = {
                "model": model,
                "max_tokens": 4096,
                "system": SYSTEM_PROMPT,
                "messages": conv,
                "tools": anth_tools,
            }
            r = client.post(endpoint, headers=headers, json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Anthropic API error {r.status_code}: {r.text[:400]}")
            data = r.json()
            blocks = data.get("content") or []
            tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
            text_parts = [str(b.get("text", "")) for b in blocks if b.get("type") == "text"]
            if not tool_uses:
                return "\n".join(p for p in text_parts if p).strip() or "(Empty response)"
            conv.append({"role": "assistant", "content": blocks})
            tool_results = []
            for tu in tool_uses:
                res_str = executor.execute(str(tu.get("name", "")), dict(tu.get("input") or {}))
                tool_results.append({"type": "tool_result", "tool_use_id": tu.get("id", ""), "content": res_str})
            conv.append({"role": "user", "content": tool_results})

    return "Tool loop reached maximum steps; review the executed tool trace and pending proposals."


def _run_gemini_loop(
    *,
    api_key: str,
    model: str,
    base_url: str,
    messages: list[dict[str, str]],
    executor: _ToolExecutor,
) -> str:
    if not api_key.strip():
        raise ValueError("Google Gemini API key is required.")
    root_url = base_url.strip().rstrip("/") or "https://generativelanguage.googleapis.com/v1beta"
    endpoint = f"{root_url}/models/{model}:generateContent"
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key.strip()}
    decls = [
        {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}
        for t in AGENT_TOOLS
    ]
    contents: list[dict[str, Any]] = []
    for m in messages[-20:]:
        role = m.get("role")
        if role in ("user", "assistant") and m.get("content"):
            contents.append({"role": "model" if role == "assistant" else "user", "parts": [{"text": str(m["content"])}]})

    with httpx.Client(timeout=60.0) as client:
        for _ in range(MAX_TOOL_ROUNDS):
            body = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": contents,
                "tools": [{"functionDeclarations": decls}],
            }
            r = client.post(endpoint, headers=headers, json=body)
            if r.status_code >= 400:
                raise RuntimeError(f"Gemini API error {r.status_code}: {r.text[:400]}")
            data = r.json()
            cand = (data.get("candidates") or [{}])[0]
            parts = (cand.get("content") or {}).get("parts") or []
            fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
            text_parts = [str(p.get("text", "")) for p in parts if "text" in p]
            if not fn_calls:
                return "\n".join(p for p in text_parts if p).strip() or "(Empty response)"
            contents.append({"role": "model", "parts": parts})
            resp_parts = []
            for fc in fn_calls:
                tname = str(fc.get("name", ""))
                res_str = executor.execute(tname, dict(fc.get("args") or {}))
                resp_parts.append({"functionResponse": {"name": tname, "response": {"result": res_str}}})
            contents.append({"role": "user", "parts": resp_parts})

    return "Tool loop reached maximum steps; review the executed tool trace and pending proposals."


def run_byok_agent_chat(
    *,
    root: Path,
    cache: AnalysisCache,
    provider: str,
    api_key: str,
    model: str,
    base_url: str,
    messages: list[dict[str, str]],
    auto_apply: bool = False,
) -> dict[str, Any]:
    provider_norm = provider.strip().lower()
    if provider_norm not in ("openai", "anthropic", "gemini"):
        raise ValueError(f"Unsupported AI provider: {provider}")
    if not model.strip():
        raise ValueError("Model name is required.")

    executor = _ToolExecutor(root=root, cache=cache, auto_apply=auto_apply)
    if provider_norm == "openai":
        reply = _run_openai_loop(api_key=api_key, model=model.strip(), base_url=base_url, messages=messages, executor=executor)
    elif provider_norm == "anthropic":
        reply = _run_anthropic_loop(api_key=api_key, model=model.strip(), base_url=base_url, messages=messages, executor=executor)
    else:
        reply = _run_gemini_loop(api_key=api_key, model=model.strip(), base_url=base_url, messages=messages, executor=executor)

    fresh_stats = cache.get(root.resolve()).stats() if executor.reanalyzed else None
    return {
        "reply": reply,
        "tool_trace": executor.tool_trace,
        "pending_edits": executor.pending_edits,
        "pending_commands": executor.pending_commands,
        "reanalyzed": executor.reanalyzed,
        "stats": fresh_stats,
    }


def get_local_cli_info(root: Path | None) -> dict[str, Any]:
    root_str = str(root.resolve()) if root else "/path/to/your/project"
    presets = []
    for key, info in LOCAL_CLI_PRESETS.items():
        binary = info["binary"]
        installed = shutil.which(binary) is not None
        presets.append(
            {
                "id": key,
                "label": info["label"],
                "binary": binary,
                "installed": installed,
                "mcp_snippet": info["mcp_snippet"].format(root=root_str),
            }
        )
    mcp_json = json.dumps(
        {
            "mcpServers": {
                "justforcoder": {
                    "command": "jfu",
                    "args": ["mcp", root_str],
                }
            }
        },
        indent=2,
    )
    return {"root": root_str, "presets": presets, "mcp_json": mcp_json}


def run_local_cli_agent(
    *,
    root: Path,
    preset: str,
    prompt: str,
    custom_cmd: str = "",
    timeout_s: int = 90,
) -> dict[str, Any]:
    prompt_clean = prompt.strip()
    if not prompt_clean:
        raise ValueError("Prompt cannot be empty.")
    root_resolved = root.resolve()

    if preset in LOCAL_CLI_PRESETS:
        info = LOCAL_CLI_PRESETS[preset]
        binary = shutil.which(info["binary"])
        if not binary:
            raise FileNotFoundError(
                f"'{info['binary']}' CLI was not found on PATH. Install it first or use BYOK API mode."
            )
        argv = [binary] + [arg.format(prompt=prompt_clean) for arg in info["args_template"]]
    elif preset == "custom":
        parts = shlex.split(custom_cmd.strip())
        if not parts:
            raise ValueError("Custom CLI command is required.")
        binary = shutil.which(parts[0])
        if not binary:
            raise FileNotFoundError(f"CLI binary '{parts[0]}' was not found on PATH.")
        replaced = [p.replace("{prompt}", prompt_clean) for p in parts[1:]]
        if not any("{prompt}" in p for p in parts[1:]):
            replaced.append(prompt_clean)
        argv = [binary] + replaced
    else:
        raise ValueError(f"Unknown CLI preset: {preset}")

    proc = subprocess.run(
        argv,
        cwd=str(root_resolved),
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    return {
        "exit_code": proc.returncode,
        "stdout": _truncate(proc.stdout or "", 12_000),
        "stderr": _truncate(proc.stderr or "", 4_000),
        "command": " ".join(argv[:2]) + " ...",
    }


def run_approved_check_command(root: Path, command: str, timeout_s: int = 30) -> dict[str, Any]:
    parts = shlex.split(command.strip())
    if not parts:
        raise ValueError("Empty command.")
    proc = subprocess.run(
        parts,
        cwd=str(root.resolve()),
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    return {
        "exit_code": proc.returncode,
        "stdout": _truncate(proc.stdout or "", 10_000),
        "stderr": _truncate(proc.stderr or "", 4_000),
    }
