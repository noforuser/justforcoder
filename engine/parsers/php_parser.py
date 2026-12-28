"""PHP (Laravel, Symfony, Slim, Eloquent) parser built on tree-sitter-php."""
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

PHP_COMMENTS = frozenset({"comment"})
PHP_ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "options"}

PHP_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_statement", "conditional_expression", "match_expression", "switch_statement"}),
    loop_types=frozenset({"for_statement", "foreach_statement", "while_statement", "do_statement"}),
    ret_types=frozenset({"return_statement"}),
    assign_types=frozenset({"assignment_expression"}),
    aug_assign_types=frozenset({"augmented_assignment_expression"}),
    call_types=frozenset({"function_call_expression", "member_call_expression", "scoped_call_expression", "object_creation_expression"}),
    bin_types=frozenset({"binary_expression"}),
    unary_types=frozenset({"unary_op_expression"}),
    attr_types=frozenset({"member_access_expression", "nullsafe_member_access_expression"}),
    index_types=frozenset({"subscript_expression"}),
    num_types=frozenset({"integer", "float"}),
    str_types=frozenset({"string", "encapsed_string", "heredoc", "nowdoc"}),
    bool_types=frozenset({"boolean"}),
    null_types=frozenset({"null"}),
    var_types=frozenset({"variable_name", "name"}),
    skip_types=frozenset({
        "comment", "visibility_modifier", "static_modifier", "final_modifier",
        "primitive_type", "named_type", "optional_type", "union_type", "attribute_list",
    }),
    throw_types=frozenset({"throw_expression"}),
    try_types=frozenset({"try_statement"}),
    break_types=frozenset({"break_statement"}),
    cont_types=frozenset({"continue_statement"}),
)

_STR_RE = re.compile(r"""['"]([^'"]*)['"]""")
_SYM_METHOD_RE = re.compile(r"methods\s*:\s*\[([^\]]+)\]", re.I)


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_php as m
    return Parser(Language(m.language_php()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, PHP_GRAMMAR)


def _extract_php_attrs(decl: Node) -> list[str]:
    res: list[str] = []
    for c in decl.named_children:
        if c.type == "attribute_list":
            res.append(ts_text(c))
    return res


def _parse_laravel_handler(arg_text: str) -> str | None:
    # `[UserController::class, 'show']` -> `UserController.show`
    m = re.search(r"([A-Za-z_]\w*)::class\s*,\s*['\"]([A-Za-z_]\w*)['\"]", arg_text)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    # `'UserController@show'` -> `UserController.show`
    m2 = re.search(r"['\"]([A-Za-z_]\w*)@([A-Za-z_]\w*)['\"]", arg_text)
    if m2:
        return f"{m2.group(1)}.{m2.group(2)}"
    return None


def parse_php(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="php", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, PHP_COMMENTS)

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t in ("require_expression", "require_once_expression", "include_expression", "include_once_expression"):
            sm = _STR_RE.search(ts_text(n))
            if sm and sm.group(1):
                spec = sm.group(1)
                facts.imports.append(ImportFacts(spec=spec, names=[], line=ts_line(n)))
        elif t == "function_call_expression":
            fn = ts_text(n.child_by_field_name("function")).lstrip("\\")
            args_n = n.child_by_field_name("arguments")
            args = [a for a in (args_n.named_children if args_n else []) if a.type == "argument"]
            if fn:
                usage.calls.add(fn)
            if fn in ("getenv", "env") and args:
                key = unquote_str(ts_text(args[0]))
                if key:
                    usage.env.setdefault(key, ts_line(n))
        elif t == "scoped_call_expression":
            scope = ts_text(n.child_by_field_name("scope")).lstrip("\\")
            mname = ts_text(n.child_by_field_name("name"))
            full = f"{scope}.{mname}" if scope else mname
            if full:
                usage.calls.add(full)
            args_n = n.child_by_field_name("arguments")
            args = [a for a in (args_n.named_children if args_n else []) if a.type == "argument"]
            if scope == "Route" and mname.lower() in PHP_ROUTE_METHODS and args:
                rpath = unquote_str(ts_text(args[0]))
                if rpath:
                    rpath = "/" + rpath.lstrip("/")
                    handler = _parse_laravel_handler(ts_text(args[1])) if len(args) > 1 else owner_func
                    facts.routes.append(RouteFacts(mname.upper(), rpath, handler or owner_func, ts_line(n)))
        elif t == "member_call_expression":
            obj = ts_text(n.child_by_field_name("object")).lstrip("$")
            mname = ts_text(n.child_by_field_name("name"))
            full = f"{obj}.{mname}" if obj else mname
            if full:
                usage.calls.add(full)
            args_n = n.child_by_field_name("arguments")
            args = [a for a in (args_n.named_children if args_n else []) if a.type == "argument"]
            if mname.lower() in PHP_ROUTE_METHODS and args:
                rpath = unquote_str(ts_text(args[0]))
                if rpath.startswith("/"):
                    handler = _parse_laravel_handler(ts_text(args[1])) if len(args) > 1 else owner_func
                    facts.routes.append(RouteFacts(mname.upper(), rpath, handler or owner_func, ts_line(n)))
        elif t == "subscript_expression":
            txt = ts_text(n)
            if txt.startswith(("$_ENV[", "$_SERVER[")):
                sm = _STR_RE.search(txt)
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1), ts_line(n))
        elif t in ("member_access_expression", "nullsafe_member_access_expression"):
            nm = n.child_by_field_name("name")
            if nm is not None:
                usage.props.add(ts_text(nm).lower())
        elif t in ("string", "encapsed_string", "heredoc", "nowdoc"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("class_declaration", "method_declaration", "function_definition"):
                scan_usage(c, usage, owner_func)

    def handle_class(cls: Node) -> None:
        cname = ts_text(cls.child_by_field_name("name"))
        prefix = ""
        for attr in _extract_php_attrs(cls):
            if "Route" in attr:
                sm = _STR_RE.search(attr)
                if sm:
                    prefix = "/" + sm.group(1).strip("/")

        body = cls.child_by_field_name("body")
        if body is None:
            return

        table_name: str | None = None
        fillable_cols: list[tuple[str, int]] = []
        for member in body.named_children:
            if member.type == "property_declaration":
                raw_p = ts_text(member)
                tm = re.search(r"\$table\s*=\s*['\"]([^'\"]+)['\"]", raw_p)
                if tm:
                    table_name = tm.group(1).lower()
                if "$fillable" in raw_p:
                    for cm in _STR_RE.finditer(raw_p.split("=", 1)[-1]):
                        fillable_cols.append((cm.group(1).lower(), ts_line(member)))
            elif member.type == "method_declaration":
                mname = ts_text(member.child_by_field_name("name"))
                if not mname:
                    continue
                qual = f"{cname}.{mname}" if cname else mname
                mbody = member.child_by_field_name("body")
                ff = FuncFacts(
                    qualname=qual,
                    name=mname,
                    line=ts_line(member),
                    end_line=member.end_point[0] + 1,
                    tokens=structural_tokens(mbody),
                    ignore_clones=has_ignore_comment(member, ignore_lines, blank_or_comment),
                )
                if mbody is not None:
                    scan_usage(mbody, ff.usage, qual)
                facts.functions.append(ff)

                for attr in _extract_php_attrs(member):
                    if "Route" in attr:
                        sm = _STR_RE.search(attr)
                        if sm:
                            sub = "/" + sm.group(1).strip("/") if sm.group(1).strip("/") else ""
                            full_path = (prefix.rstrip("/") + sub) or "/"
                            mm = _SYM_METHOD_RE.search(attr)
                            methods = _STR_RE.findall(mm.group(1)) if mm else ["GET"]
                            for meth in methods or ["GET"]:
                                facts.routes.append(RouteFacts(meth.upper(), full_path, qual, ts_line(member)))

        if table_name:
            facts.orm_models.append((table_name, ts_line(cls), fillable_cols))
            if cname:
                facts.orm_class_tables[cname] = table_name

    def walk(container: Node) -> None:
        for child in container.named_children:
            ct = child.type
            if ct == "namespace_use_declaration":
                for clause in child.named_children:
                    if clause.type == "namespace_use_clause":
                        raw_c = ts_text(clause).strip()
                        if " as " in raw_c:
                            spec, alias = [p.strip() for p in raw_c.split(" as ", 1)]
                        else:
                            spec = raw_c
                            alias = spec.split("\\")[-1]
                        facts.imports.append(ImportFacts(spec=spec, names=[(spec.split("\\")[-1], alias)], module_alias=alias, line=ts_line(clause)))
            elif ct == "namespace_definition":
                body = child.child_by_field_name("body")
                if body is not None:
                    walk(body)
            elif ct == "class_declaration":
                handle_class(child)
            elif ct == "function_definition":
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
                        scan_usage(body, ff.usage, fname)
                    facts.functions.append(ff)
            else:
                scan_usage(child, facts.module, None)

    walk(tree.root_node)
    return facts
