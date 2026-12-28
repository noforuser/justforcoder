"""Kotlin (Spring Boot, Ktor, JPA, Android/Jetpack Compose) parser built on tree-sitter-kotlin."""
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

KOTLIN_COMMENTS = frozenset({"line_comment", "block_comment", "multiline_comment"})
SPRING_MAPPING = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE",
    "RequestMapping": "GET",
}
KTOR_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

KOTLIN_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_expression", "when_expression"}),
    loop_types=frozenset({"for_statement", "while_statement", "do_while_statement"}),
    ret_types=frozenset({"jump_expression"}),
    assign_types=frozenset({"assignment"}),
    aug_assign_types=frozenset(),
    decl_init_types=frozenset({"property_declaration"}),
    call_types=frozenset({"call_expression"}),
    bin_types=frozenset({
        "additive_expression", "multiplicative_expression", "comparison_expression",
        "equality_expression", "conjunction_expression", "disjunction_expression", "elvis_expression",
    }),
    unary_types=frozenset({"prefix_expression"}),
    attr_types=frozenset({"navigation_expression"}),
    index_types=frozenset({"indexing_expression"}),
    num_types=frozenset({"integer_literal", "real_literal", "long_literal", "hex_literal"}),
    str_types=frozenset({"string_literal", "line_string_literal", "multi_line_string_literal", "character_literal"}),
    bool_types=frozenset({"boolean_literal"}),
    null_types=frozenset({"null_literal"}),
    var_types=frozenset({"simple_identifier", "identifier", "this_expression"}),
    skip_types=frozenset({
        "user_type", "nullable_type", "modifiers", "annotation",
        "line_comment", "block_comment", "multiline_comment",
    }),
    try_types=frozenset({"try_expression"}),
)

_STR_RE = re.compile(r'"([^"]*)"')
_METHOD_IN_ANN = re.compile(r"RequestMethod\.(GET|POST|PUT|PATCH|DELETE)", re.I)


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_kotlin as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, KOTLIN_GRAMMAR)


def _extract_annotations(decl: Node) -> list[tuple[str, str]]:
    res: list[tuple[str, str]] = []
    for c in decl.named_children:
        if c.type == "modifiers":
            for m in c.named_children:
                if m.type == "annotation":
                    raw = ts_text(m)
                    nm = raw.lstrip("@").split("(", 1)[0].split(".")[-1].strip()
                    res.append((nm, raw))
    return res


def _find_child(node: Node, *types: str) -> Node | None:
    for c in node.named_children:
        if c.type in types:
            return c
    return None


def parse_kotlin(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="kotlin", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, KOTLIN_COMMENTS)

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t == "call_expression":
            callee = n.named_children[0] if n.named_children else None
            fname = ts_text(callee)
            if fname:
                usage.calls.add(fname)
            tail = fname.rsplit(".", 1)[-1]
            # Extract string arguments inside value_arguments / call_suffix
            suffix = _find_child(n, "value_arguments", "call_suffix")
            raw_args = ts_text(suffix) if suffix is not None else ""
            if fname in ("System.getenv", "env.getProperty", "dotenv.get") or tail == "getenv":
                sm = _STR_RE.search(raw_args)
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1).replace(".", "_"), ts_line(n))
            elif tail.lower() in KTOR_METHODS:
                sm = _STR_RE.search(raw_args)
                if sm and sm.group(1).startswith("/"):
                    facts.routes.append(RouteFacts(tail.upper(), sm.group(1), owner_func, ts_line(n)))
        elif t == "navigation_expression":
            parts = ts_text(n).rsplit(".", 1)
            if len(parts) == 2 and parts[1].isidentifier():
                usage.props.add(parts[1].lower())
        elif t in ("string_literal", "line_string_literal", "multi_line_string_literal"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("class_declaration", "object_declaration", "function_declaration"):
                scan_usage(c, usage, owner_func)

    def handle_fn(fn_node: Node, owner_cls: str | None, class_prefix: str = "") -> None:
        name_n = fn_node.child_by_field_name("name") or _find_child(fn_node, "identifier", "simple_identifier")
        mname = ts_text(name_n)
        if not mname:
            return
        qual = f"{owner_cls}.{mname}" if owner_cls else mname
        body = _find_child(fn_node, "function_body")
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

        for aname, raw in _extract_annotations(fn_node):
            if aname == "Composable":
                facts.is_server = False
                facts.has_jsx = True
            elif aname in SPRING_MAPPING:
                method = SPRING_MAPPING[aname]
                rm = _METHOD_IN_ANN.search(raw)
                if rm:
                    method = rm.group(1).upper()
                sm = _STR_RE.search(raw)
                sub = "/" + sm.group(1).strip("/") if (sm and sm.group(1).strip("/")) else ""
                full_path = (class_prefix.rstrip("/") + sub) or "/"
                facts.routes.append(RouteFacts(method, full_path, qual, ts_line(fn_node)))

    def handle_class(cls: Node) -> None:
        name_n = cls.child_by_field_name("name") or _find_child(cls, "identifier", "type_identifier")
        cname = ts_text(name_n)
        anns = _extract_annotations(cls)
        prefix = ""
        is_entity = False
        table_name = cname.lower()

        for aname, raw in anns:
            if aname == "RequestMapping":
                sm = _STR_RE.search(raw)
                if sm:
                    prefix = "/" + sm.group(1).strip("/")
            elif aname == "Entity":
                is_entity = True
            elif aname == "Table":
                is_entity = True
                m = re.search(r'name\s*=\s*"([^"]+)"', raw) or _STR_RE.search(raw)
                if m:
                    table_name = m.group(1).lower()

        entity_cols: list[tuple[str, int]] = []
        # Primary constructor properties (data class User(val id: Long, val email: String))
        pctor = _find_child(cls, "primary_constructor")
        if is_entity and pctor is not None:
            for cp in pctor.named_children:
                if cp.type == "class_parameter":
                    pnm = ts_text(cp.child_by_field_name("name") or _find_child(cp, "identifier", "simple_identifier"))
                    if pnm:
                        entity_cols.append((pnm.lower(), ts_line(cp)))

        body = _find_child(cls, "class_body")
        if body is not None:
            for member in body.named_children:
                if member.type == "property_declaration" and is_entity:
                    vdecl = _find_child(member, "variable_declaration")
                    pnm = ts_text(_find_child(vdecl, "identifier", "simple_identifier")) if vdecl else ""
                    if pnm:
                        entity_cols.append((pnm.lower(), ts_line(member)))
                elif member.type == "function_declaration":
                    handle_fn(member, cname, class_prefix=prefix)
                elif member.type in ("class_declaration", "object_declaration"):
                    handle_class(member)

        if is_entity and table_name:
            facts.orm_models.append((table_name, ts_line(cls), entity_cols))
            if cname:
                facts.orm_class_tables[cname] = table_name

    for child in tree.root_node.named_children:
        ct = child.type
        if ct in ("import", "import_header"):
            raw_imp = ts_text(child).removeprefix("import").strip()
            if " as " in raw_imp:
                spec, alias = [p.strip() for p in raw_imp.split(" as ", 1)]
            else:
                spec = raw_imp
                alias = spec.split(".")[-1]
            facts.imports.append(ImportFacts(spec=spec, names=[(spec.split(".")[-1], alias)], module_alias=alias, line=ts_line(child)))
        elif ct == "import_list":
            for imp in child.named_children:
                raw_imp = ts_text(imp).removeprefix("import").strip()
                if raw_imp:
                    short = raw_imp.split(".")[-1]
                    facts.imports.append(ImportFacts(spec=raw_imp, names=[(short, short)], module_alias=short, line=ts_line(imp)))
        elif ct in ("class_declaration", "object_declaration"):
            handle_class(child)
        elif ct == "function_declaration":
            handle_fn(child, None)
        else:
            scan_usage(child, facts.module, None)

    return facts
