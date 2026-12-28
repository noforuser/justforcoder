"""Tests for BYOK AI Agent tool loop, approval/apply flow, CLI/MCP info, and security hardening."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.app import create_app


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self) -> dict:
        return self._payload


def test_byok_agent_tool_loop_approval_apply_and_rescan(tmp_path: Path):
    proj = tmp_path / "sample_app"
    proj.mkdir()
    (proj / "app.py").write_text("def broken(:\n    return 1\n", encoding="utf-8")

    app = create_app(proj, db_path=tmp_path / "sec.db", require_auth=False)
    client = TestClient(app)

    # Confirm initial syntax error exists
    initial = client.get("/api/analysis").json()
    assert initial["stats"]["coverage"]["syntax_error_files"] == 1

    # Mock OpenAI-compatible 3-turn tool loop: jfu_diagnostics -> write_file -> final summary
    responses = iter(
        [
            _FakeResponse(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {"id": "tc_1", "type": "function", "function": {"name": "jfu_diagnostics", "arguments": "{}"}},
                                ],
                            }
                        }
                    ]
                }
            ),
            _FakeResponse(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "tc_2",
                                        "type": "function",
                                        "function": {
                                            "name": "write_file",
                                            "arguments": json.dumps(
                                                {
                                                    "path": "app.py",
                                                    "content": "def fixed():\n    return 1\n",
                                                    "summary": "Fix syntax error in app.py",
                                                }
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            ),
            _FakeResponse(
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Proposed fix queued for approval.",
                            }
                        }
                    ]
                }
            ),
        ]
    )

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            return next(responses)

    with patch("server.ai_agent.httpx.Client", _FakeClient):
        res = client.post(
            "/api/ai/chat",
            headers={"X-AI-Api-Key": "sk-secret-user-key-999"},
            json={
                "provider": "openai",
                "model": "gpt-4.1-mini",
                "auto_apply": False,
                "messages": [{"role": "user", "content": "Fix the syntax error"}],
            },
        )
    assert res.status_code == 200
    body = res.json()
    assert body["reply"] == "Proposed fix queued for approval."
    assert len(body["tool_trace"]) == 2
    assert len(body["pending_edits"]) == 1
    assert body["pending_edits"][0]["path"] == "app.py"
    assert body["reanalyzed"] is False

    # User approves and applies the queued edit -> triggers immediate justforcoder rescan
    apply_res = client.post(
        "/api/ai/apply-edit",
        json={"path": body["pending_edits"][0]["path"], "content": body["pending_edits"][0]["content"]},
    )
    assert apply_res.status_code == 200
    applied = apply_res.json()
    assert applied["ok"] is True
    assert applied["syntax_error_files"] == 0
    assert (proj / "app.py").read_text(encoding="utf-8") == "def fixed():\n    return 1\n"

    # API key must NEVER appear in audit logs
    audit_db = (tmp_path / "sec.db").read_bytes()
    assert b"sk-secret-user-key-999" not in audit_db


def test_ai_security_boundaries_and_cli_info(tmp_path: Path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "main.py").write_text("def ok():\n    return 42\n", encoding="utf-8")
    (proj / ".env").write_text("SECRET=topsecret\n", encoding="utf-8")

    # 1. Path traversal and .env modification are strictly rejected
    app = create_app(proj, db_path=tmp_path / "sec.db", require_auth=False)
    client = TestClient(app)

    assert client.post("/api/ai/apply-edit", json={"path": "../evil.py", "content": "x=1"}).status_code == 400
    assert client.post("/api/ai/apply-edit", json={"path": ".env", "content": "SECRET=hacked"}).status_code == 400
    assert (proj / ".env").read_text(encoding="utf-8") == "SECRET=topsecret\n"

    # 2. Local CLI / MCP info endpoint returns ready-to-copy snippets
    cli_info = client.get("/api/ai/cli-info")
    assert cli_info.status_code == 200
    info = cli_info.json()
    assert "mcpServers" in info["mcp_json"]
    preset_ids = {p["id"] for p in info["presets"]}
    assert {"claude", "codex", "gemini", "agy"} <= preset_ids

    # 3. Approved check command executes inside project root
    cmd_res = client.post("/api/ai/run-command", json={"command": "python3 -c 'print(123)'"})
    assert cmd_res.status_code == 200
    assert cmd_res.json()["exit_code"] == 0
    assert "123" in cmd_res.json()["stdout"]

    # 4. Public demo mode blocks all AI execution endpoints
    demo_app = create_app(proj, db_path=tmp_path / "demo.db", require_auth=False, public_demo=True)
    demo_client = TestClient(demo_app)
    assert demo_client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 403
    assert demo_client.post("/api/ai/apply-edit", json={"path": "main.py", "content": "x=1"}).status_code == 403
    assert demo_client.post("/api/ai/run-command", json={"command": "echo hi"}).status_code == 403
    assert demo_client.post("/api/ai/cli-run", json={"preset": "claude", "prompt": "hi"}).status_code == 403
