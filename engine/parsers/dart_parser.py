"""Dart & Flutter (Flutter UI, Dio/http, Shelf/Dart Frog, Drift/sqflite) parser built on tree-sitter-dart."""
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

DART_COMMENTS = frozenset({"comment", "documentation_comment"})
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
FLUTTER_WIDGET_BASES = {
    "StatelessWidget", "StatefulWidget", "State", "HookWidget",
    "ConsumerWidget", "ConsumerStatefulWidget", "HookConsumerWidget",
    "ChangeNotifier", "StateNotifier", "Cubit", "Bloc",
}
FLUTTER_UI_PREFIXES = (
    "package:flutter/", "package:flutter_", "package:cupertino_icons/",
    "package:provider/", "package:riverpod/", "package:flutter_riverpod/",
    "package:flutter_bloc/", "package:go_router/", "package:get/",
)

DART_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_statement", "conditional_expression", "switch_statement", "switch_expression"}),
    loop_types=frozenset({"for_statement", "while_statement", "do_statement"}),
    ret_types=frozenset({"return_statement"}),
    assign_types=frozenset({"assignment_expression"}),
    aug_assign_types=frozenset(),
    decl_init_types=frozenset({"initialized_variable_definition"}),
    call_types=frozenset({"argument_part"}),
    bin_types=frozenset({
        "additive_expression", "multiplicative_expression", "relational_expression",
        "equality_expression", "logical_and_expression", "logical_or_expression",
        "if_null_expression", "bitwise_and_expression", "bitwise_or_expression",
        "bitwise_xor_expression", "shift_expression",
    }),
    unary_types=frozenset({"unary_expression"}),
    attr_types=frozenset({"unconditional_assignable_selector", "conditional_assignable_selector"}),
    index_types=frozenset({"index_selector"}),
    num_types=frozenset({"decimal_integer_literal", "decimal_floating_point_literal", "hex_integer_literal"}),
    str_types=frozenset({"string_literal"}),
    bool_types=frozenset({"true", "false"}),
    null_types=frozenset({"null_literal"}),
    var_types=frozenset({"identifier", "this"}),
    skip_types=frozenset({
        "type_identifier", "type_arguments", "void_type", "inferred_type",
        "const_builtin", "final_builtin", "comment", "documentation_comment",
        "annotation", "formal_parameter_list", "additive_operator",
        "multiplicative_operator", "relational_operator", "equality_operator",
    }),
    throw_types=frozenset({"throw_expression"}),
    try_types=frozenset({"try_statement"}),
    break_types=frozenset({"break_statement"}),
    cont_types=frozenset({"continue_statement"}),
)

_STR_RE = re.compile(r"""['"]([^'"]*)['"]""")
_DART_INTERP_RE = re.compile(r"\$\{[^}]+\}|\$[A-Za-z_]\w*")
_DRIFT_COL_RE = re.compile(r"\b(?:Int|Text|Bool|Real|DateTime|Blob)Column\s+get\s+([A-Za-z_]\w*)")


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_dart as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, DART_GRAMMAR)


def _norm_dart_url(raw: str) -> str:
    s = unquote_str(raw)
    return _DART_INTERP_RE.sub("{}", s)


def _extract_sig_name(sig: Node) -> str:
    if sig.type == "method_signature":
        for c in sig.named_children:
            nm = _extract_sig_name(c)
            if nm:
                return nm
        return ""
    n = sig.child_by_field_name("name")
    if n is not None:
        return ts_text(n)
    for c in sig.named_children:
        if c.type == "identifier":
            return ts_text(c)
    return ""


def _extract_args(arg_part: Node) -> list[Node]:
    for c in arg_part.named_children:
        if c.type == "arguments":
            return [a for a in c.named_children if a.type in ("argument", "named_argument")]
    return []


def _extract_url_from_arg(arg_node: Node) -> str:
    txt = ts_text(arg_node).strip()
    # Handle Uri.parse("..."), Uri.http("host", "/path"), or plain string literal
    if "Uri.parse" in txt or "Uri.https" in txt or "Uri.http" in txt:
        strs = _STR_RE.findall(txt)
        for s in reversed(strs):
            norm = _DART_INTERP_RE.sub("{}", s)
            if "/" in norm:
                return norm
    sm = _STR_RE.search(txt)
    return _DART_INTERP_RE.sub("{}", sm.group(1)) if sm else ""


def parse_dart(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="dart", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, DART_COMMENTS)

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        # 1. Inspect Dart sibling call/selector chains: base + selector(.m) + selector(args)
        children = n.named_children
        i = 0
        while i < len(children):
            c = children[i]
            if c.type in ("identifier", "this") and i + 1 < len(children) and children[i + 1].type == "selector":
                chain = [ts_text(c)]
                j = i + 1
                while j < len(children) and children[j].type == "selector":
                    sel = children[j]
                    first_inner = sel.named_children[0] if sel.named_children else None
                    if first_inner is None:
                        j += 1
                        continue
                    if first_inner.type in ("unconditional_assignable_selector", "conditional_assignable_selector"):
                        idx_n = next((x for x in first_inner.named_children if x.type == "index_selector"), None)
                        if idx_n is not None:
                            # Platform.environment["KEY"] or dotenv.env["KEY"]
                            full_recv = ".".join(chain)
                            if full_recv in ("Platform.environment", "dotenv.env", "env"):
                                sm = _STR_RE.search(ts_text(idx_n))
                                if sm and sm.group(1):
                                    usage.env.setdefault(sm.group(1), ts_line(idx_n))
                        else:
                            attr = ts_text(first_inner).lstrip("?.")
                            if attr:
                                chain.append(attr)
                                usage.props.add(attr.lower())
                    elif first_inner.type == "argument_part":
                        fname = ".".join(chain)
                        args = _extract_args(first_inner)
                        if fname:
                            usage.calls.add(fname)
                        tail = chain[-1]
                        recv = chain[0] if len(chain) >= 2 else ""
                        # String/bool/int.fromEnvironment("KEY")
                        if tail == "fromEnvironment" and args:
                            key = unquote_str(ts_text(args[0]))
                            if key:
                                usage.env.setdefault(key, ts_line(sel))
                        # HTTP client vs Shelf/Dart Frog router registration
                        elif tail.lower() in HTTP_METHODS and args:
                            raw_url = _extract_url_from_arg(args[0])
                            if raw_url:
                                is_router = recv.lower() in ("router", "app", "server", "api") and len(args) >= 2
                                if is_router and raw_url.startswith("/"):
                                    h_txt = ts_text(args[1]).strip()
                                    handler = h_txt.split(".")[-1] if re.match(r"^[A-Za-z_][\w.]*$", h_txt) else owner_func
                                    facts.routes.append(RouteFacts(tail.upper(), raw_url, handler, ts_line(sel)))
                                elif raw_url.startswith(("/", "http://", "https://", "{}/")):
                                    usage.http.append((tail.upper(), raw_url, ts_line(sel)))
                    j += 1
                i = j
                continue
            i += 1

        if n.type == "string_literal":
            s = _norm_dart_url(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in children:
            if c.type not in ("class_definition", "mixin_declaration", "extension_declaration"):
                scan_usage(c, usage, owner_func)

    def handle_members(container: Node, owner_cls: str | None) -> None:
        children = container.named_children
        i = 0
        while i < len(children):
            c = children[i]
            ct = c.type
            if ct in ("function_signature", "method_signature", "getter_signature", "setter_signature"):
                mname = _extract_sig_name(c)
                body = children[i + 1] if (i + 1 < len(children) and children[i + 1].type == "function_body") else None
                end_ln = (body.end_point[0] + 1) if body is not None else (c.end_point[0] + 1)
                if mname:
                    qual = f"{owner_cls}.{mname}" if owner_cls else mname
                    ff = FuncFacts(
                        qualname=qual,
                        name=mname,
                        line=ts_line(c),
                        end_line=end_ln,
                        tokens=structural_tokens(body),
                        ignore_clones=has_ignore_comment(c, ignore_lines, blank_or_comment),
                    )
                    if body is not None:
                        scan_usage(body, ff.usage, qual)
                    facts.functions.append(ff)
                i += 2 if body is not None else 1
                continue
            elif ct == "class_definition":
                handle_class(c)
            elif ct in ("mixin_declaration", "extension_declaration"):
                nm = ts_text(c.child_by_field_name("name"))
                body = c.child_by_field_name("body") or next((x for x in c.named_children if x.type == "class_body"), None)
                if body is not None:
                    handle_members(body, nm or owner_cls)
            elif ct == "import_or_export":
                raw = ts_text(c)
                sm = _STR_RE.search(raw)
                if sm and sm.group(1):
                    spec = sm.group(1)
                    if spec.startswith(FLUTTER_UI_PREFIXES):
                        facts.is_server = False
                        facts.has_jsx = True
                    alias_m = re.search(r"\bas\s+([A-Za-z_]\w*)", raw)
                    alias = alias_m.group(1) if alias_m else spec.rsplit("/", 1)[-1].removesuffix(".dart")
                    facts.imports.append(ImportFacts(spec=spec, names=[], module_alias=alias, line=ts_line(c)))
            elif ct == "part_directive":
                sm = _STR_RE.search(ts_text(c))
                if sm and sm.group(1):
                    facts.imports.append(ImportFacts(spec=sm.group(1), names=[], line=ts_line(c)))
            else:
                scan_usage(c, facts.module, owner_cls)
            i += 1

    def handle_class(cls: Node) -> None:
        cname = ts_text(cls.child_by_field_name("name"))
        super_n = cls.child_by_field_name("superclass")
        super_txt = ts_text(super_n) if super_n is not None else ""
        for base in FLUTTER_WIDGET_BASES:
            if re.search(rf"\b{base}\b", super_txt):
                facts.is_server = False
                facts.has_jsx = True
                break

        body = cls.child_by_field_name("body")
        if body is None:
            return

        # Drift ORM table class (`class Users extends Table { IntColumn get id => ...; }`)
        if re.search(r"\bextends\s+Table\b", super_txt) and cname:
            cols = [(col.lower(), ts_line(cls)) for col in _DRIFT_COL_RE.findall(ts_text(body))]
            tname = cname.lower()
            facts.orm_models.append((tname, ts_line(cls), cols))
            facts.orm_class_tables[cname] = tname

        handle_members(body, cname)

    handle_members(tree.root_node, None)
    return facts
