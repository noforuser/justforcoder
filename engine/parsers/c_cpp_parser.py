"""C and C++ parser built on tree-sitter-c and tree-sitter-cpp."""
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

C_COMMENTS = frozenset({"comment"})
CPP_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

C_CPP_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_statement", "conditional_expression", "switch_statement"}),
    loop_types=frozenset({"for_statement", "for_range_loop", "while_statement", "do_statement"}),
    ret_types=frozenset({"return_statement"}),
    assign_types=frozenset({"assignment_expression"}),
    aug_assign_types=frozenset(),
    decl_init_types=frozenset({"init_declarator"}),
    call_types=frozenset({"call_expression", "new_expression"}),
    bin_types=frozenset({"binary_expression"}),
    unary_types=frozenset({"unary_expression"}),
    attr_types=frozenset({"field_expression"}),
    index_types=frozenset({"subscript_expression"}),
    num_types=frozenset({"number_literal"}),
    str_types=frozenset({"string_literal", "raw_string_literal", "char_literal"}),
    bool_types=frozenset({"true", "false"}),
    null_types=frozenset({"null", "nullptr"}),
    var_types=frozenset({"identifier", "field_identifier", "this"}),
    skip_types=frozenset({
        "primitive_type", "type_identifier", "sized_type_specifier", "type_qualifier",
        "storage_class_specifier", "template_argument_list", "comment", "access_specifier",
    }),
    throw_types=frozenset({"throw_statement"}),
    try_types=frozenset({"try_statement"}),
    break_types=frozenset({"break_statement"}),
    cont_types=frozenset({"continue_statement"}),
)

_CROW_ROUTE_RE = re.compile(r'CROW_ROUTE\s*\([^,]+,\s*"([^"]+)"\s*\)')


@lru_cache(maxsize=2)
def _parser(kind: str) -> Parser:
    if kind == "cpp":
        import tree_sitter_cpp as m
        return Parser(Language(m.language()))
    import tree_sitter_c as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, C_CPP_GRAMMAR)


def _extract_func_name(decl: Node | None) -> str:
    """Unwrap pointer/reference/function declarators to get `func` or `Class::method`."""
    cur = decl
    while cur is not None:
        if cur.type in ("identifier", "field_identifier", "qualified_identifier", "destructor_name", "operator_name"):
            return ts_text(cur).replace("::", ".")
        nxt = cur.child_by_field_name("declarator")
        if nxt is not None:
            cur = nxt
            continue
        break
    return ""


def _parse_c_or_cpp(path: str, source: str, lang: str) -> FileFacts:
    facts = FileFacts(path=path, lang=lang, is_server=True)
    tree = _parser(lang).parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, C_COMMENTS)

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t == "preproc_include":
            pnode = n.child_by_field_name("path")
            if pnode is not None:
                raw = ts_text(pnode).strip()
                spec = raw.strip('"<>')
                if spec:
                    facts.imports.append(ImportFacts(spec=spec, names=[], line=ts_line(n)))
        elif t == "call_expression":
            fn = n.child_by_field_name("function")
            args_n = n.child_by_field_name("arguments")
            args = [a for a in (args_n.named_children if args_n else []) if a.type not in C_COMMENTS]
            fname = ts_text(fn).replace("::", ".").replace("->", ".")
            if fname:
                usage.calls.add(fname)
            tail = fname.rsplit(".", 1)[-1]
            if tail in ("getenv", "secure_getenv") and args and args[0].type in ("string_literal", "raw_string_literal"):
                key = unquote_str(ts_text(args[0]))
                if key:
                    usage.env.setdefault(key, ts_line(n))
            elif tail.lower() in CPP_HTTP_METHODS and args and args[0].type in ("string_literal", "raw_string_literal"):
                rpath = unquote_str(ts_text(args[0]))
                if rpath.startswith("/") and len(args) >= 2:
                    handler = ts_text(args[1]).replace("::", ".") if args[1].type in ("identifier", "qualified_identifier") else owner_func
                    facts.routes.append(RouteFacts(tail.upper(), rpath, handler, ts_line(n)))
            elif "CROW_ROUTE" in fname:
                cm = _CROW_ROUTE_RE.search(ts_text(n))
                if cm and cm.group(1).startswith("/"):
                    facts.routes.append(RouteFacts("GET", cm.group(1), owner_func, ts_line(n)))
        elif t == "field_expression":
            fld = n.child_by_field_name("field")
            if fld is not None:
                usage.props.add(ts_text(fld).lower())
        elif t in ("string_literal", "raw_string_literal"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("function_definition", "class_specifier", "struct_specifier"):
                scan_usage(c, usage, owner_func)

    def handle_fn(fn_node: Node, owner_class: str | None = None) -> None:
        raw_name = _extract_func_name(fn_node.child_by_field_name("declarator"))
        if not raw_name:
            return
        if owner_class and "." not in raw_name:
            qual = f"{owner_class}.{raw_name}"
        else:
            qual = raw_name
        short = qual.rsplit(".", 1)[-1]
        body = fn_node.child_by_field_name("body")
        ff = FuncFacts(
            qualname=qual,
            name=short,
            line=ts_line(fn_node),
            end_line=fn_node.end_point[0] + 1,
            tokens=structural_tokens(body),
            ignore_clones=has_ignore_comment(fn_node, ignore_lines, blank_or_comment),
        )
        if body is not None:
            scan_usage(body, ff.usage, qual)
        facts.functions.append(ff)

    def walk(container: Node, owner_class: str | None = None) -> None:
        for child in container.named_children:
            ct = child.type
            if ct == "preproc_include":
                pnode = child.child_by_field_name("path")
                if pnode is not None:
                    spec = ts_text(pnode).strip().strip('"<>')
                    if spec:
                        facts.imports.append(ImportFacts(spec=spec, names=[], line=ts_line(child)))
            elif ct == "function_definition":
                handle_fn(child, owner_class=owner_class)
            elif ct in ("class_specifier", "struct_specifier"):
                cname = ts_text(child.child_by_field_name("name"))
                body = child.child_by_field_name("body")
                if body is not None:
                    walk(body, owner_class=cname or owner_class)
            elif ct == "namespace_definition":
                body = child.child_by_field_name("body")
                if body is not None:
                    walk(body, owner_class=owner_class)
            elif ct in ("declaration", "template_declaration", "linkage_specification"):
                # Handle `class Foo { ... };` wrapped in a declaration or template_declaration
                sub_walked = False
                for sub in child.named_children:
                    if sub.type in ("class_specifier", "struct_specifier", "function_definition", "declaration_list"):
                        sub_walked = True
                        if sub.type == "function_definition":
                            handle_fn(sub, owner_class=owner_class)
                        elif sub.type == "declaration_list":
                            walk(sub, owner_class=owner_class)
                        else:
                            cname = ts_text(sub.child_by_field_name("name"))
                            body = sub.child_by_field_name("body")
                            if body is not None:
                                walk(body, owner_class=cname or owner_class)
                if not sub_walked:
                    scan_usage(child, facts.module, None)
            else:
                scan_usage(child, facts.module, None)

    walk(tree.root_node)
    return facts


def parse_c(path: str, source: str) -> FileFacts:
    return _parse_c_or_cpp(path, source, "c")


def parse_cpp(path: str, source: str) -> FileFacts:
    return _parse_c_or_cpp(path, source, "cpp")
