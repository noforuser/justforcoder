"""Swift (Vapor, Fluent, SwiftUI, UIKit) parser built on tree-sitter-swift."""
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
from .base import FileFacts, FuncFacts, ImportFacts, RouteFacts, Usage

SWIFT_COMMENTS = frozenset({"comment", "multiline_comment"})
VAPOR_METHODS = {"get", "post", "put", "patch", "delete", "on"}
SWIFT_UI_IMPORTS = {"SwiftUI", "UIKit", "AppKit"}

SWIFT_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_statement", "guard_statement", "switch_statement", "ternary_expression"}),
    loop_types=frozenset({"for_statement", "while_statement", "repeat_while_statement"}),
    ret_types=frozenset({"control_transfer_statement"}),
    assign_types=frozenset({"assignment"}),
    aug_assign_types=frozenset(),
    decl_init_types=frozenset({"property_declaration"}),
    call_types=frozenset({"call_expression"}),
    bin_types=frozenset({
        "additive_expression", "multiplicative_expression", "comparison_expression",
        "equality_expression", "conjunction_expression", "disjunction_expression", "nil_coalescing_expression",
    }),
    unary_types=frozenset({"prefix_expression"}),
    attr_types=frozenset({"navigation_expression"}),
    index_types=frozenset({"indexing_expression"}),
    num_types=frozenset({"integer_literal", "real_literal", "hex_literal"}),
    str_types=frozenset({"line_string_literal", "multi_line_string_literal"}),
    bool_types=frozenset({"boolean_literal"}),
    null_types=frozenset({"nil"}),
    var_types=frozenset({"simple_identifier", "self_expression"}),
    skip_types=frozenset({
        "user_type", "optional_type", "modifiers", "attribute",
        "comment", "multiline_comment",
    }),
    try_types=frozenset({"do_statement", "try_expression"}),
)

_STR_RE = re.compile(r'"([^"]*)"')
_FIELD_KEY_RE = re.compile(r'@Field\s*\(\s*key\s*:\s*"([^"]+)"\s*\)')


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_swift as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, SWIFT_GRAMMAR)


def parse_swift(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="swift", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, SWIFT_COMMENTS)

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t == "call_expression":
            callee = n.named_children[0] if n.named_children else None
            fname = ts_text(callee)
            if fname:
                usage.calls.add(fname)
            tail = fname.rsplit(".", 1)[-1]
            suffix = next((c for c in n.named_children if c.type == "call_suffix"), None)
            val_args = []
            if suffix is not None:
                va = next((c for c in suffix.named_children if c.type == "value_arguments"), None)
                if va is not None:
                    val_args = [a for a in va.named_children if a.type == "value_argument"]
            # Vapor Environment.get("KEY")
            if fname == "Environment.get" and val_args:
                sm = _STR_RE.search(ts_text(val_args[0]))
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1), ts_line(n))
            # Vapor routes: app.get("api", "users", ":id", use: getUser)
            elif tail in VAPOR_METHODS and val_args and fname != "Environment.get":
                segs: list[str] = []
                handler = owner_func
                for arg in val_args:
                    atxt = ts_text(arg).strip()
                    if atxt.startswith("use:"):
                        handler = atxt.split(":", 1)[1].strip().split(".")[-1]
                    else:
                        sm = _STR_RE.fullmatch(atxt)
                        if sm:
                            segs.append(sm.group(1).strip("/"))
                if segs:
                    rpath = "/" + "/".join(s for s in segs if s)
                    facts.routes.append(RouteFacts(tail.upper(), rpath, handler, ts_line(n)))
        elif t == "indexing_expression":
            txt = ts_text(n)
            if "environment[" in txt:
                sm = _STR_RE.search(txt)
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1), ts_line(n))
        elif t == "navigation_expression":
            parts = ts_text(n).rsplit(".", 1)
            if len(parts) == 2 and parts[1].isidentifier():
                usage.props.add(parts[1].lower())
        elif t in ("line_string_literal", "multi_line_string_literal"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("class_declaration", "function_declaration"):
                scan_usage(c, usage, owner_func)

    def handle_fn(fn_node: Node, owner_cls: str | None) -> None:
        mname = ts_text(fn_node.child_by_field_name("name"))
        if not mname:
            return
        qual = f"{owner_cls}.{mname}" if owner_cls else mname
        body = fn_node.child_by_field_name("body")
        ff = FuncFacts(
            qualname=qual,
            name=mname,
            line=ts_line(fn_node),
            end_line=fn_node.end_point[0] + 1,
            tokens=structural_tokens(body),
            ignore_clones=has_ignore_comment(fn_node, ignore_lines, blank_or_comment),
        )
        if body is not None:
            scan_usage(body, ff.usage, qual)
        facts.functions.append(ff)

    def handle_type(cls: Node) -> None:
        cname = ts_text(cls.child_by_field_name("name"))
        body = cls.child_by_field_name("body")
        if body is None:
            return
        schema_name: str | None = None
        cols: list[tuple[str, int]] = []
        for member in body.named_children:
            if member.type == "property_declaration":
                raw_p = ts_text(member)
                sm = re.search(r'static\s+let\s+schema\s*=\s*"([^"]+)"', raw_p)
                if sm:
                    schema_name = sm.group(1).lower()
                fm = _FIELD_KEY_RE.search(raw_p)
                if fm:
                    cols.append((fm.group(1).lower(), ts_line(member)))
            elif member.type == "function_declaration":
                handle_fn(member, cname)
            elif member.type == "class_declaration":
                handle_type(member)
        if schema_name:
            facts.orm_models.append((schema_name, ts_line(cls), cols))
            if cname:
                facts.orm_class_tables[cname] = schema_name

    for child in tree.root_node.named_children:
        ct = child.type
        if ct == "import_declaration":
            raw_imp = ts_text(child).removeprefix("import").strip()
            parts = raw_imp.split()
            spec = parts[-1] if parts else ""
            if spec:
                if spec in SWIFT_UI_IMPORTS:
                    facts.is_server = False
                facts.imports.append(ImportFacts(spec=spec, names=[(spec, spec)], module_alias=spec, line=ts_line(child)))
        elif ct == "class_declaration":
            handle_type(child)
        elif ct == "function_declaration":
            handle_fn(child, None)
        else:
            scan_usage(child, facts.module, None)

    return facts
