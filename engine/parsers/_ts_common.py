"""Shared tree-sitter helpers for language parsers."""
from __future__ import annotations

from dataclasses import dataclass
from tree_sitter import Node

CMP_OPS = {
    "==": "==", "===": "==", "!=": "!=", "!==": "!=", "<>": "!=",
    "<": "<", "<=": "<=", ">": ">", ">=": ">=", "instanceof": "==", "is": "==",
}
BOOL_OPS = {"&&": "and", "||": "or", "and": "and", "or": "or", "??": "or"}
AUG_OPS = ("+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", ".=")


def ts_text(n: Node | None) -> str:
    return n.text.decode("utf-8", "replace") if n is not None and n.text is not None else ""


def ts_line(n: Node) -> int:
    return n.start_point[0] + 1


def unquote_str(s: str) -> str:
    s = s.strip()
    if not s:
        return ""
    # Rust raw strings: r#"..."#, r"..."
    if s.startswith("r#") and '"' in s:
        first_q = s.find('"')
        hashes = first_q - 1
        suffix = '"' + "#" * hashes
        if s.endswith(suffix) and len(s) > first_q + len(suffix):
            return s[first_q + 1 : -len(suffix)]
    # C# verbatim / interpolated prefixes: @"...", $"...", $@"...", @$"..."
    if s.startswith(('$@"', '@$"')):
        s = s[2:]
    elif len(s) >= 3 and s[0] in ("@", "$", "r", "b", "u", "L", "R") and s[1] in ('"', "'"):
        s = s[1:]
    # Triple-quoted strings (Kotlin, Swift, Scala)
    for q3 in ('"""', "'''"):
        if len(s) >= 6 and s.startswith(q3) and s.endswith(q3):
            return s[3:-3]
    if len(s) >= 2 and s[0] in ('"', "'", "`") and s[-1] == s[0]:
        return s[1:-1]
    return s


def collect_tree_ignore_lines(
    root: Node,
    source: str,
    comment_types: set[str] | frozenset[str],
) -> tuple[set[int], set[int]]:
    ignore_lines: set[int] = set()
    blank_or_comment: set[int] = {
        idx for idx, ln in enumerate(source.splitlines(), start=1) if not ln.strip()
    }
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type in comment_types:
            txt = ts_text(n)
            for lno in range(n.start_point[0] + 1, n.end_point[0] + 2):
                blank_or_comment.add(lno)
                if "jfu:ignore" in txt.lower():
                    ignore_lines.add(lno)
        else:
            stack.extend(n.children)
    return ignore_lines, blank_or_comment


def has_ignore_comment(n: Node, ignore_lines: set[int], blank_or_comment: set[int]) -> bool:
    if not ignore_lines:
        return False
    ln = ts_line(n)
    if ln in ignore_lines:
        return True
    cur = ln - 1
    while cur >= 1 and cur in blank_or_comment:
        if cur in ignore_lines:
            return True
        cur -= 1
    return False


def collect_tree_syntax_errors(root: Node) -> list[tuple[int, str]]:
    if not root.has_error:
        return []
    out: list[tuple[int, str]] = []
    seen_lines: set[int] = set()
    stack = [root]
    while stack and len(out) < 5:
        n = stack.pop()
        if n.type == "ERROR" or n.is_missing:
            ln = ts_line(n)
            if ln not in seen_lines:
                seen_lines.add(ln)
                raw = ts_text(n).strip()
                snippet = raw.splitlines()[0][:48] if raw else n.type
                msg = (
                    f"Missing expected syntax near '{snippet}'"
                    if n.is_missing
                    else f"Syntax error near '{snippet}'"
                )
                out.append((ln, msg))
        else:
            stack.extend(reversed(n.children))
    return out


def extract_binary_op(n: Node) -> str:
    op_n = n.child_by_field_name("operator")
    if op_n is not None:
        return ts_text(op_n).strip()
    for c in n.children:
        if c.is_named and c.type.endswith("_operator"):
            return ts_text(c).strip()
        if not c.is_named:
            t = ts_text(c).strip()
            if t and t not in ("(", ")", "[", "]", "{", "}", ",", ";"):
                return t
    return ""


@dataclass(frozen=True)
class TokenGrammar:
    if_types: frozenset[str]
    loop_types: frozenset[str]
    ret_types: frozenset[str]
    assign_types: frozenset[str]
    aug_assign_types: frozenset[str]
    call_types: frozenset[str]
    bin_types: frozenset[str]
    unary_types: frozenset[str]
    attr_types: frozenset[str]
    index_types: frozenset[str]
    num_types: frozenset[str]
    str_types: frozenset[str]
    bool_types: frozenset[str]
    null_types: frozenset[str]
    var_types: frozenset[str]
    skip_types: frozenset[str]
    throw_types: frozenset[str] = frozenset()
    try_types: frozenset[str] = frozenset()
    break_types: frozenset[str] = frozenset()
    cont_types: frozenset[str] = frozenset()
    decl_init_types: frozenset[str] = frozenset()


def build_structural_tokens(node: Node | None, cfg: TokenGrammar) -> list[str]:
    """Emit language-neutral structural AST tokens matching Python/JS/Java/Go."""
    out: list[str] = []
    if node is None:
        return out

    def visit(n: Node) -> None:
        if not n.is_named:
            return
        t = n.type
        if t in cfg.skip_types:
            return
        recurse = True
        if t in cfg.if_types:
            out.append("IF")
        elif t in cfg.loop_types:
            out.append("LOOP")
        elif t in cfg.ret_types:
            out.append("RET")
        elif t in cfg.decl_init_types:
            # Only count variable declarations that actually initialize a value
            val = n.child_by_field_name("value") or n.child_by_field_name("initializer")
            if val is not None:
                out.append("ASSIGN")
        elif t in cfg.aug_assign_types:
            op = extract_binary_op(n)
            if not op:
                txt = ts_text(n)
                for cand in AUG_OPS:
                    if cand in txt:
                        op = cand
                        break
            out.append("ASSIGN")
            if op and op != "=":
                out.append("OP:" + op.rstrip("="))
        elif t in cfg.assign_types:
            op = extract_binary_op(n)
            out.append("ASSIGN")
            if op and op != "=" and op.endswith("="):
                out.append("OP:" + op.rstrip("="))
        elif t in cfg.call_types:
            out.append("CALL")
        elif t in cfg.bin_types:
            op = extract_binary_op(n)
            if op in CMP_OPS:
                out.append("CMP:" + CMP_OPS[op])
            elif op in BOOL_OPS:
                out.append("BOOL:" + BOOL_OPS[op])
            elif op:
                out.append("OP:" + op)
        elif t in cfg.unary_types:
            op = extract_binary_op(n)
            if op in ("!", "not"):
                out.append("NOT")
            elif op == "-":
                out.append("NEG")
        elif t in cfg.attr_types:
            out.append("ATTR")
        elif t in cfg.index_types:
            out.append("INDEX")
        elif t in cfg.num_types:
            out.append("NUM")
            recurse = False
        elif t in cfg.str_types:
            out.append("STR")
            recurse = False
        elif t in cfg.bool_types:
            out.append("BOOL")
            recurse = False
        elif t in cfg.null_types:
            out.append("NULL")
            recurse = False
        elif t in cfg.var_types:
            out.append("VAR")
            recurse = False
        elif t in cfg.throw_types:
            out.append("THROW")
        elif t in cfg.try_types:
            out.append("TRY")
        elif t in cfg.break_types:
            out.append("BREAK")
            recurse = False
        elif t in cfg.cont_types:
            out.append("CONT")
            recurse = False

        if recurse:
            for c in n.children:
                visit(c)

    for c in node.children:
        visit(c)
    return out
