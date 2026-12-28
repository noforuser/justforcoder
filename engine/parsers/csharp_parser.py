"""C# / .NET (ASP.NET Core, Minimal APIs, Entity Framework Core) parser built on tree-sitter-c-sharp."""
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

CSHARP_COMMENTS = frozenset({"comment"})
ASPNET_HTTP_ATTRS = {
    "HttpGet": "GET",
    "HttpPost": "POST",
    "HttpPut": "PUT",
    "HttpPatch": "PATCH",
    "HttpDelete": "DELETE",
    "HttpHead": "HEAD",
    "HttpOptions": "OPTIONS",
}
MINIMAL_API_MAP = {
    "MapGet": "GET",
    "MapPost": "POST",
    "MapPut": "PUT",
    "MapPatch": "PATCH",
    "MapDelete": "DELETE",
}
HTTP_CLIENT_METHODS = {
    "GetAsync": "GET",
    "GetStringAsync": "GET",
    "GetFromJsonAsync": "GET",
    "PostAsync": "POST",
    "PostAsJsonAsync": "POST",
    "PutAsync": "PUT",
    "PutAsJsonAsync": "PUT",
    "PatchAsync": "PATCH",
    "DeleteAsync": "DELETE",
}

CSHARP_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if_statement", "conditional_expression", "switch_statement", "switch_expression"}),
    loop_types=frozenset({"for_statement", "foreach_statement", "while_statement", "do_statement"}),
    ret_types=frozenset({"return_statement"}),
    assign_types=frozenset({"assignment_expression"}),
    aug_assign_types=frozenset(),
    decl_init_types=frozenset({"variable_declarator"}),
    call_types=frozenset({"invocation_expression", "object_creation_expression"}),
    bin_types=frozenset({"binary_expression"}),
    unary_types=frozenset({"prefix_unary_expression"}),
    attr_types=frozenset({"member_access_expression"}),
    index_types=frozenset({"element_access_expression"}),
    num_types=frozenset({"integer_literal", "real_literal"}),
    str_types=frozenset({"string_literal", "verbatim_string_literal", "interpolated_string_expression", "raw_string_literal", "character_literal"}),
    bool_types=frozenset({"boolean_literal"}),
    null_types=frozenset({"null_literal"}),
    var_types=frozenset({"identifier", "this_expression"}),
    skip_types=frozenset({
        "predefined_type", "generic_name", "qualified_name", "nullable_type", "array_type",
        "modifier", "attribute_list", "comment", "parameter_list", "type_parameter_list",
    }),
    throw_types=frozenset({"throw_statement", "throw_expression"}),
    try_types=frozenset({"try_statement"}),
    break_types=frozenset({"break_statement"}),
    cont_types=frozenset({"continue_statement"}),
)

CSHARP_UI_PREFIXES = (
    "Microsoft.AspNetCore.Components",
    "Microsoft.Maui",
    "System.Windows",
    "Avalonia",
)

_STR_RE = re.compile(r'"([^"]*)"')
_DBSET_RE = re.compile(r"\bDbSet\s*<\s*([A-Za-z_]\w*)\s*>")
_CS_INTERP_RE = re.compile(r"\{[^}]+\}")
_RAZOR_PAGE_RE = re.compile(r'^\s*@page\s+"([^"]+)"', re.M)
_RAZOR_USING_RE = re.compile(r"^\s*@using\s+([A-Za-z0-9_.]+)", re.M)


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_c_sharp as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, CSHARP_GRAMMAR)


def _extract_attributes(decl: Node) -> list[tuple[str, str]]:
    res: list[tuple[str, str]] = []
    for c in decl.named_children:
        if c.type == "attribute_list":
            for attr in c.named_children:
                if attr.type == "attribute":
                    nm = ts_text(attr.child_by_field_name("name")).split(".")[-1].removesuffix("Attribute")
                    res.append((nm, ts_text(attr)))
    return res


def _join_route(prefix: str, sub: str, controller_name: str) -> str:
    ctrl = controller_name.removesuffix("Controller").lower() if controller_name else ""
    p = prefix.replace("[controller]", ctrl).replace("[Controller]", ctrl)
    s = sub.replace("[controller]", ctrl).replace("[Controller]", ctrl)
    if s.startswith("/"):
        return s
    joined = "/".join(part.strip("/") for part in (p, s) if part and part.strip("/"))
    return "/" + joined if joined else "/"


def _norm_cs_url(raw: str) -> str:
    return _CS_INTERP_RE.sub("{}", unquote_str(raw))


def parse_csharp(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="csharp", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, CSHARP_COMMENTS)
    group_prefixes: dict[str, str] = {}

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t == "variable_declarator":
            vname = ts_text(n.child_by_field_name("name"))
            raw_v = ts_text(n)
            if vname and "MapGroup" in raw_v:
                sm = _STR_RE.search(raw_v)
                if sm and sm.group(1):
                    group_prefixes[vname] = "/" + sm.group(1).strip("/")
        elif t == "invocation_expression":
            fn = n.child_by_field_name("function")
            args_n = n.child_by_field_name("arguments")
            args = [a for a in (args_n.named_children if args_n else []) if a.type == "argument"]
            fname = ts_text(fn)
            if fname:
                usage.calls.add(fname)
            tail = fname.rsplit(".", 1)[-1]
            recv = fname.rsplit(".", 1)[0] if "." in fname else ""
            # Env var & IConfiguration lookups
            if tail in ("GetEnvironmentVariable", "GetConnectionString") and args:
                key = unquote_str(ts_text(args[0]))
                if key:
                    usage.env.setdefault(key.replace(":", "_"), ts_line(n))
            elif tail.startswith("GetValue") and args:
                key = unquote_str(ts_text(args[0]))
                if key:
                    usage.env.setdefault(key.replace(":", "_"), ts_line(n))
            # Minimal API route mapping (including MapGroup prefixes)
            elif tail in MINIMAL_API_MAP and args:
                rpath = unquote_str(ts_text(args[0]))
                if rpath:
                    pref = group_prefixes.get(recv, "")
                    full_rpath = (pref.rstrip("/") + "/" + rpath.lstrip("/")) if pref else ("/" + rpath.lstrip("/"))
                    handler = ts_text(args[1]).split(".")[-1] if len(args) > 1 and args[1].named_children and args[1].named_children[0].type in ("identifier", "member_access_expression") else owner_func
                    facts.routes.append(RouteFacts(MINIMAL_API_MAP[tail], full_rpath, handler, ts_line(n)))
            # HttpClient calls (supports generic GetFromJsonAsync<T>($"/api/users/{id}"))
            else:
                base_tail = tail.split("<", 1)[0]
                if base_tail in HTTP_CLIENT_METHODS and args:
                    raw_url = _norm_cs_url(ts_text(args[0]))
                    if raw_url.startswith(("/", "http://", "https://")):
                        usage.http.append((HTTP_CLIENT_METHODS[base_tail], raw_url, ts_line(n)))
        elif t == "element_access_expression":
            txt = ts_text(n)
            if any(k in txt for k in ("Configuration[", "_configuration[", "config[", "EnvironmentVariables[")):
                sm = _STR_RE.search(txt)
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1).replace(":", "_"), ts_line(n))
        elif t == "member_access_expression":
            nm = n.child_by_field_name("name")
            if nm is not None:
                usage.props.add(ts_text(nm).lower())
        elif t in ("string_literal", "verbatim_string_literal", "raw_string_literal", "interpolated_string_expression"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("class_declaration", "record_declaration", "struct_declaration", "method_declaration"):
                scan_usage(c, usage, owner_func)

    def handle_type(cls: Node) -> None:
        cname = ts_text(cls.child_by_field_name("name"))
        attrs = _extract_attributes(cls)
        prefix = ""
        is_entity = False
        table_name = cname.lower()

        for aname, raw in attrs:
            if aname == "Route":
                sm = _STR_RE.search(raw)
                if sm:
                    prefix = sm.group(1)
            elif aname == "Table":
                is_entity = True
                sm = _STR_RE.search(raw)
                if sm:
                    table_name = sm.group(1).lower()

        body = cls.child_by_field_name("body")
        if body is None:
            return

        entity_cols: list[tuple[str, int]] = []
        for member in body.named_children:
            mt = member.type
            if mt == "property_declaration":
                pnm = ts_text(member.child_by_field_name("name"))
                raw_prop = ts_text(member)
                # EF Core DbContext `public DbSet<Order> Orders { get; set; }`
                dm = _DBSET_RE.search(raw_prop)
                if dm:
                    facts.module.orm_refs.add(dm.group(1))
                elif is_entity and pnm:
                    entity_cols.append((pnm.lower(), ts_line(member)))
            elif mt == "method_declaration":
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

                for aname, raw in _extract_attributes(member):
                    if aname in ASPNET_HTTP_ATTRS:
                        sm = _STR_RE.search(raw)
                        sub = sm.group(1) if sm else ""
                        full_path = _join_route(prefix, sub, cname)
                        facts.routes.append(RouteFacts(ASPNET_HTTP_ATTRS[aname], full_path, qual, ts_line(member)))
                    elif aname == "Route":
                        sm = _STR_RE.search(raw)
                        if sm:
                            full_path = _join_route(prefix, sm.group(1), cname)
                            facts.routes.append(RouteFacts("GET", full_path, qual, ts_line(member)))
            elif mt in ("class_declaration", "record_declaration", "struct_declaration"):
                handle_type(member)

        if is_entity and table_name:
            facts.orm_models.append((table_name, ts_line(cls), entity_cols))
            if cname:
                facts.orm_class_tables[cname] = table_name

    def walk(container: Node) -> None:
        for child in container.named_children:
            ct = child.type
            if ct == "using_directive":
                raw = ts_text(child).removeprefix("global ").removeprefix("using ").removeprefix("static ").rstrip(";").strip()
                if "=" in raw:
                    alias, spec = [p.strip() for p in raw.split("=", 1)]
                    if spec.startswith(CSHARP_UI_PREFIXES):
                        facts.is_server = False
                    facts.imports.append(ImportFacts(spec=spec, names=[(spec.split(".")[-1], alias)], module_alias=alias, line=ts_line(child)))
                elif raw:
                    if raw.startswith(CSHARP_UI_PREFIXES):
                        facts.is_server = False
                    short = raw.split(".")[-1]
                    facts.imports.append(ImportFacts(spec=raw, names=[(short, short)], module_alias=short, line=ts_line(child)))
            elif ct in ("namespace_declaration", "file_scoped_namespace_declaration"):
                body = child.child_by_field_name("body")
                walk(body if body is not None else child)
            elif ct in ("class_declaration", "record_declaration", "struct_declaration"):
                handle_type(child)
            elif ct == "local_function_statement":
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
            elif ct == "global_statement":
                walk(child)
            else:
                scan_usage(child, facts.module, None)

    walk(tree.root_node)
    return facts


def parse_razor(path: str, source: str) -> FileFacts:
    """Parse Blazor `.razor` component files by extracting directives and `@code { ... }` C# blocks."""
    # Extract `@code { ... }` block if present and wrap in a synthetic class for tree-sitter-c-sharp
    code_match = re.search(r"@code\s*\{", source)
    cs_body = ""
    line_offset = 0
    if code_match:
        start_idx = code_match.end()
        line_offset = source[:start_idx].count("\n")
        depth = 1
        pos = start_idx
        while pos < len(source) and depth > 0:
            ch = source[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            pos += 1
        cs_body = source[start_idx : pos - 1] if depth == 0 else source[start_idx:]

    comp_name = path.rsplit("/", 1)[-1].removesuffix(".razor") or "RazorComponent"
    synthetic = f"public class {comp_name} {{\n{cs_body}\n}}\n"
    facts = parse_csharp(path, synthetic)
    facts.is_server = False
    facts.has_jsx = True
    # Shift extracted function line numbers back to the original `.razor` coordinates
    if line_offset > 0:
        for fn in facts.functions:
            fn.line = max(1, fn.line - 1 + line_offset)
            fn.end_line = max(fn.line, fn.end_line - 1 + line_offset)
    for m in _RAZOR_USING_RE.finditer(source):
        spec = m.group(1).strip()
        if spec:
            ln = source[: m.start()].count("\n") + 1
            short = spec.split(".")[-1]
            facts.imports.append(ImportFacts(spec=spec, names=[(short, short)], module_alias=short, line=ln))
    return facts
