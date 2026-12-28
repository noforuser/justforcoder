"""Scala (Play, Akka HTTP, Http4s) parser built on tree-sitter-scala."""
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

SCALA_COMMENTS = frozenset({"comment", "block_comment"})

SCALA_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_expression", "match_expression"}),
    loop_types=frozenset({"for_expression", "while_expression", "do_while_expression"}),
    ret_types=frozenset({"return_expression"}),
    assign_types=frozenset({"assignment_expression"}),
    aug_assign_types=frozenset(),
    decl_init_types=frozenset({"val_definition", "var_definition"}),
    call_types=frozenset({"call_expression", "instance_expression"}),
    bin_types=frozenset({"infix_expression"}),
    unary_types=frozenset({"prefix_expression"}),
    attr_types=frozenset({"field_expression"}),
    index_types=frozenset(),
    num_types=frozenset({"integer_literal", "floating_point_literal"}),
    str_types=frozenset({"string", "interpolated_string_expression", "character_literal"}),
    bool_types=frozenset({"boolean_literal"}),
    null_types=frozenset({"null_literal"}),
    var_types=frozenset({"identifier", "this"}),
    skip_types=frozenset({
        "type_identifier", "generic_type", "modifiers", "annotation",
        "comment", "block_comment",
    }),
    throw_types=frozenset({"throw_expression"}),
    try_types=frozenset({"try_expression"}),
)

_STR_RE = re.compile(r'"([^"]*)"')
_SCALA_ROUTE_METHODS = {"get", "post", "put", "patch", "delete"}


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_scala as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, SCALA_GRAMMAR)


def parse_scala(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="scala", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, SCALA_COMMENTS)

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t == "call_expression":
            fn = n.child_by_field_name("function")
            args_n = n.child_by_field_name("arguments")
            fname = ts_text(fn)
            if fname:
                usage.calls.add(fname)
            raw_args = ts_text(args_n)
            if fname in ("sys.env", "sys.env.get", "sys.env.getOrElse", "System.getenv"):
                sm = _STR_RE.search(raw_args)
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1), ts_line(n))
            elif fname.rsplit(".", 1)[-1].lower() in _SCALA_ROUTE_METHODS:
                sm = _STR_RE.search(raw_args)
                if sm and sm.group(1).startswith("/"):
                    facts.routes.append(RouteFacts(fname.rsplit(".", 1)[-1].upper(), sm.group(1), owner_func, ts_line(n)))
        elif t == "field_expression":
            fld = n.child_by_field_name("field")
            if fld is not None:
                usage.props.add(ts_text(fld).lower())
        elif t in ("string", "interpolated_string_expression"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("class_definition", "object_definition", "trait_definition", "function_definition"):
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

    def walk(container: Node, owner_cls: str | None = None) -> None:
        for child in container.named_children:
            ct = child.type
            if ct == "import_declaration":
                raw_imp = ts_text(child).removeprefix("import").strip()
                short = raw_imp.split(".")[-1].strip("{}_ ")
                facts.imports.append(ImportFacts(spec=raw_imp, names=[(short, short)] if short else [], module_alias=short or None, line=ts_line(child)))
            elif ct in ("class_definition", "object_definition", "trait_definition"):
                cname = ts_text(child.child_by_field_name("name"))
                full_cls = f"{owner_cls}.{cname}" if (owner_cls and cname) else (cname or owner_cls)
                body = child.child_by_field_name("body")
                if body is not None:
                    walk(body, owner_cls=full_cls)
            elif ct == "function_definition":
                handle_fn(child, owner_cls)
            else:
                scan_usage(child, facts.module, owner_cls)

    walk(tree.root_node)
    return facts
