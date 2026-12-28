"""Bash / Shell script parser built on tree-sitter-bash."""
from __future__ import annotations

from functools import lru_cache
import re

from tree_sitter import Language, Node, Parser

from ..util import looks_like_sql
from ._ts_common import (
    TokenGrammar,
    build_structural_tokens,
    collect_tree_ignore_lines,
    collect_tree_syntax_errors,
    has_ignore_comment,
    ts_line,
    ts_text,
    unquote_str,
)
from .base import FileFacts, FuncFacts, ImportFacts, Usage

BASH_COMMENTS = frozenset({"comment"})
SHELL_BUILTINS = {
    "PATH", "HOME", "PWD", "OLDPWD", "USER", "SHELL", "TERM", "LANG", "LC_ALL",
    "IFS", "RANDOM", "LINENO", "SECONDS", "UID", "EUID", "PPID", "SHLVL",
    "HOSTNAME", "HOSTTYPE", "OSTYPE", "MACHTYPE", "TMPDIR", "EDITOR",
}
_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")

BASH_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_statement", "case_statement"}),
    loop_types=frozenset({"for_statement", "c_style_for_statement", "while_statement"}),
    ret_types=frozenset(),
    assign_types=frozenset({"variable_assignment"}),
    aug_assign_types=frozenset(),
    call_types=frozenset({"command", "command_substitution"}),
    bin_types=frozenset({"binary_expression", "list"}),
    unary_types=frozenset({"unary_expression", "negated_command"}),
    attr_types=frozenset(),
    index_types=frozenset({"subscript"}),
    num_types=frozenset({"number"}),
    str_types=frozenset({"string", "raw_string", "ansi_c_string"}),
    bool_types=frozenset(),
    null_types=frozenset(),
    var_types=frozenset({"variable_name", "simple_expansion", "expansion"}),
    skip_types=frozenset({"comment"}),
)


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_bash as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, BASH_GRAMMAR)


def parse_bash(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="bash", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, BASH_COMMENTS)

    # Track locally assigned uppercase names so we only flag external env references
    assigned_vars: set[str] = set()
    stk = [tree.root_node]
    while stk:
        cur = stk.pop()
        if cur.type == "variable_assignment":
            vname = ts_text(cur.child_by_field_name("name"))
            if vname:
                assigned_vars.add(vname)
        else:
            stk.extend(cur.children)

    def scan_usage(n: Node, usage: Usage) -> None:
        t = n.type
        if t == "command":
            cmd_name = ts_text(n.child_by_field_name("name")).strip()
            args = [c for c in n.named_children if c != n.child_by_field_name("name") and c.type not in BASH_COMMENTS]
            if cmd_name:
                usage.calls.add(cmd_name)
            # `source ./helpers.sh` or `. ./helpers.sh`
            if cmd_name in ("source", ".") and args:
                spec = unquote_str(ts_text(args[0]))
                if spec:
                    facts.imports.append(ImportFacts(spec=spec, names=[], line=ts_line(n)))
            # `curl -X POST https://.../api/...`
            elif cmd_name in ("curl", "wget") and args:
                method = "GET"
                arg_texts = [unquote_str(ts_text(a)) for a in args]
                for i, at in enumerate(arg_texts):
                    if at in ("-X", "--request") and i + 1 < len(arg_texts):
                        method = arg_texts[i + 1].upper()
                    elif at in ("-d", "--data", "--data-raw", "--json") and method == "GET":
                        method = "POST"
                for at in arg_texts:
                    if at.startswith(("http://", "https://")) or "/api/" in at or at.startswith("/"):
                        norm_at = re.sub(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?", "{}", at)
                        usage.http.append((method, norm_at, ts_line(n)))
                        break
        elif t in ("simple_expansion", "expansion"):
            raw = ts_text(n).lstrip("$").strip("{}")
            key = re.split(r"[:#%/-]", raw, maxsplit=1)[0].strip()
            if key and _ENV_KEY_RE.match(key) and key not in SHELL_BUILTINS and key not in assigned_vars:
                usage.env.setdefault(key, ts_line(n))
        elif t in ("string", "raw_string", "ansi_c_string"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type != "function_definition":
                scan_usage(c, usage)

    for child in tree.root_node.named_children:
        if child.type == "function_definition":
            fname = ts_text(child.child_by_field_name("name"))
            body = child.child_by_field_name("body")
            if fname:
                ff = FuncFacts(
                    qualname=fname,
                    name=fname,
                    line=ts_line(child),
                    end_line=child.end_point[0] + 1,
                    tokens=structural_tokens(body),
                    ignore_clones=has_ignore_comment(child, ignore_lines, blank_or_comment),
                )
                if body is not None:
                    scan_usage(body, ff.usage)
                facts.functions.append(ff)
        else:
            scan_usage(child, facts.module)

    return facts
