"""Rust (Actix-web, Axum, Rocket, SQLx, Diesel, SeaORM) parser built on tree-sitter-rust."""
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

RUST_ROUTE_ATTRS = {"get", "post", "put", "patch", "delete", "head", "options"}
RUST_COMMENTS = frozenset({"line_comment", "block_comment"})

RUST_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_expression", "match_expression"}),
    loop_types=frozenset({"for_expression", "while_expression", "loop_expression"}),
    ret_types=frozenset({"return_expression"}),
    assign_types=frozenset({"assignment_expression"}),
    aug_assign_types=frozenset({"compound_assignment_expr"}),
    decl_init_types=frozenset({"let_declaration"}),
    call_types=frozenset({"call_expression", "macro_invocation"}),
    bin_types=frozenset({"binary_expression"}),
    unary_types=frozenset({"unary_expression"}),
    attr_types=frozenset({"field_expression"}),
    index_types=frozenset({"index_expression"}),
    num_types=frozenset({"integer_literal", "float_literal"}),
    str_types=frozenset({"string_literal", "raw_string_literal", "char_literal"}),
    bool_types=frozenset({"boolean_literal"}),
    null_types=frozenset(),
    var_types=frozenset({"identifier", "field_identifier", "self"}),
    skip_types=frozenset({
        "type_identifier", "primitive_type", "generic_type", "scoped_type_identifier",
        "reference_type", "lifetime", "mutable_specifier", "visibility_modifier",
        "line_comment", "block_comment", "attribute_item",
    }),
    break_types=frozenset({"break_expression"}),
    cont_types=frozenset({"continue_expression"}),
)

_STR_RE = re.compile(r'"([^"]*)"')
_METHOD_RE = re.compile(r'method\s*=\s*"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"', re.I)
_SEA_ORM_TABLE_RE = re.compile(r'table_name\s*=\s*"([^"]+)"')
_DIESEL_TABLE_RE = re.compile(r"([A-Za-z_]\w*)\s*\([^)]*\)\s*\{([^}]*)\}", re.S)
_DIESEL_COL_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*->", re.M)


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_rust as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, RUST_GRAMMAR)


def _extract_use_specs(use_node: Node) -> list[ImportFacts]:
    """Expand `use crate::foo::{a, b};` or `use std::env;` into ImportFacts."""
    raw = ts_text(use_node).strip()
    raw = re.sub(r"^pub(?:\([^)]*\))?\s+", "", raw)
    raw = raw.removeprefix("use").rstrip(";").strip()
    ln = ts_line(use_node)
    if "{" in raw and "}" in raw:
        prefix, rest = raw.split("{", 1)
        prefix = prefix.rstrip(":").strip()
        items = [x.strip() for x in rest.rsplit("}", 1)[0].split(",") if x.strip()]
        names: list[tuple[str, str]] = []
        for item in items:
            if " as " in item:
                nm, al = [p.strip() for p in item.split(" as ", 1)]
                names.append((nm, al))
            elif item == "self":
                tail = prefix.split("::")[-1]
                names.append((tail, tail))
            else:
                names.append((item.split("::")[-1], item.split("::")[-1]))
        return [ImportFacts(spec=prefix, names=names, module_alias=prefix.split("::")[-1], line=ln)]
    if " as " in raw:
        spec, alias = [p.strip() for p in raw.split(" as ", 1)]
        return [ImportFacts(spec=spec, names=[(spec.split("::")[-1], alias)], module_alias=alias, line=ln)]
    short = raw.split("::")[-1]
    return [ImportFacts(spec=raw, names=[(short, short)], module_alias=short, line=ln)]


def _parse_axum_handler(node: Node) -> tuple[str, str | None]:
    """Extract (METHOD, handler_name) from Axum `get(handler)` or `routing::post(h)`."""
    txt = ts_text(node).strip()
    m = re.match(r"^(?:[A-Za-z_]\w*::)*(get|post|put|patch|delete|head|options)\s*\(\s*([A-Za-z0-9_:]+)\s*\)", txt)
    if m:
        return m.group(1).upper(), m.group(2).split("::")[-1]
    return "", None


def parse_rust(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="rust", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, RUST_COMMENTS)

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t == "call_expression":
            fn = n.child_by_field_name("function")
            args_n = n.child_by_field_name("arguments")
            args = [a for a in (args_n.named_children if args_n else []) if a.type not in RUST_COMMENTS]
            fname = ts_text(fn).replace("::", ".")
            if fname:
                usage.calls.add(fname)
            tail = fname.rsplit(".", 1)[-1]
            # Env var lookups: env::var("KEY"), std::env::var_os("KEY"), dotenvy::var("KEY")
            if tail in ("var", "var_os") and ("env" in fname.lower() or "dotenv" in fname.lower()) and args:
                if args[0].type in ("string_literal", "raw_string_literal"):
                    key = unquote_str(ts_text(args[0]))
                    if key:
                        usage.env.setdefault(key, ts_line(n))
            # Axum / Actix / Rocket router registrations
            if tail == "route" and len(args) >= 2 and args[0].type in ("string_literal", "raw_string_literal"):
                rpath = unquote_str(ts_text(args[0]))
                if rpath.startswith("/"):
                    rmethod, rhandler = _parse_axum_handler(args[1])
                    if rmethod:
                        facts.routes.append(RouteFacts(rmethod, rpath, rhandler or owner_func, ts_line(n)))
            elif tail.lower() in RUST_ROUTE_ATTRS and args and args[0].type in ("string_literal", "raw_string_literal"):
                raw_url = unquote_str(ts_text(args[0]))
                if "reqwest" in fname.lower() or raw_url.startswith(("http://", "https://")):
                    usage.http.append((tail.upper(), raw_url, ts_line(n)))
                elif raw_url.startswith("/") and len(args) >= 2:
                    handler = ts_text(args[-1]).split("::")[-1].split(".")[-1]
                    facts.routes.append(RouteFacts(tail.upper(), raw_url, handler or owner_func, ts_line(n)))
        elif t == "macro_invocation":
            mname = ts_text(n.child_by_field_name("macro")).replace("::", ".")
            raw_m = ts_text(n)
            if mname.endswith(("env", "option_env")):
                sm = _STR_RE.search(raw_m)
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1), ts_line(n))
            elif mname.endswith("table"):
                dm = _DIESEL_TABLE_RE.search(raw_m)
                if dm:
                    tname = dm.group(1).lower()
                    cols = [(c.lower(), ts_line(n)) for c in _DIESEL_COL_RE.findall(dm.group(2))]
                    facts.orm_models.append((tname, ts_line(n), cols))
            else:
                for sm in _STR_RE.finditer(raw_m):
                    s = sm.group(1)
                    if len(s) > 10 and looks_like_sql(s):
                        usage.sql.append((s, ts_line(n)))
        elif t == "field_expression":
            fld = n.child_by_field_name("field")
            if fld is not None:
                usage.props.add(ts_text(fld).lower())
        elif t in ("string_literal", "raw_string_literal"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("function_item", "impl_item"):
                scan_usage(c, usage, owner_func)

    def handle_fn(fn_node: Node, pending_attrs: list[str], owner_type: str | None = None) -> None:
        fname = ts_text(fn_node.child_by_field_name("name"))
        if not fname:
            return
        qual = f"{owner_type}.{fname}" if owner_type else fname
        body = fn_node.child_by_field_name("body")
        ff = FuncFacts(
            qualname=qual,
            name=fname,
            line=ts_line(fn_node),
            end_line=fn_node.end_point[0] + 1,
            tokens=structural_tokens(body),
            ignore_clones=has_ignore_comment(fn_node, ignore_lines, blank_or_comment),
        )
        if body is not None:
            scan_usage(body, ff.usage, qual)
        facts.functions.append(ff)

        for attr_raw in pending_attrs:
            am = re.match(r"^#\[\s*(?:[A-Za-z_]\w*::)?([A-Za-z_]\w*)\s*\((.*)\)\s*\]$", attr_raw, re.S)
            if not am:
                continue
            aname = am.group(1).lower()
            inner = am.group(2)
            if aname in RUST_ROUTE_ATTRS:
                sm = _STR_RE.search(inner)
                if sm and sm.group(1).startswith("/"):
                    facts.routes.append(RouteFacts(aname.upper(), sm.group(1), qual, ts_line(fn_node)))
            elif aname == "route":
                sm = _STR_RE.search(inner)
                mm = _METHOD_RE.search(inner)
                if sm and sm.group(1).startswith("/"):
                    facts.routes.append(
                        RouteFacts((mm.group(1) if mm else "GET").upper(), sm.group(1), qual, ts_line(fn_node))
                    )

    def handle_struct(st_node: Node, pending_attrs: list[str]) -> None:
        sname = ts_text(st_node.child_by_field_name("name"))
        tname = None
        for attr_raw in pending_attrs:
            m = _SEA_ORM_TABLE_RE.search(attr_raw)
            if m:
                tname = m.group(1).lower()
                break
        if tname:
            cols: list[tuple[str, int]] = []
            body = st_node.child_by_field_name("body")
            if body is not None:
                for fld in body.named_children:
                    if fld.type == "field_declaration":
                        fnm = ts_text(fld.child_by_field_name("name"))
                        if fnm:
                            cols.append((fnm.lower(), ts_line(fld)))
            facts.orm_models.append((tname, ts_line(st_node), cols))
            if sname:
                facts.orm_class_tables[sname] = tname

    def walk_items(container: Node, owner_type: str | None = None) -> None:
        pending_attrs: list[str] = []
        for child in container.named_children:
            ct = child.type
            if ct == "attribute_item":
                pending_attrs.append(ts_text(child))
                continue
            if ct in RUST_COMMENTS:
                continue
            if ct == "use_declaration":
                facts.imports.extend(_extract_use_specs(child))
            elif ct == "mod_item":
                mname = ts_text(child.child_by_field_name("name"))
                body = child.child_by_field_name("body")
                if body is None and mname:
                    facts.imports.append(ImportFacts(spec=f"mod::{mname}", names=[(mname, mname)], module_alias=mname, line=ts_line(child)))
                elif body is not None:
                    walk_items(body, owner_type=owner_type)
            elif ct == "function_item":
                handle_fn(child, pending_attrs, owner_type=owner_type)
            elif ct == "struct_item":
                handle_struct(child, pending_attrs)
            elif ct == "impl_item":
                ty = ts_text(child.child_by_field_name("type")).split("<", 1)[0].strip()
                body = child.child_by_field_name("body")
                if body is not None:
                    walk_items(body, owner_type=ty or owner_type)
            else:
                scan_usage(child, facts.module, None)
            pending_attrs = []

    walk_items(tree.root_node)
    return facts
