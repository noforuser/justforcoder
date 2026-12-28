"""Ruby (Rails, Sinatra, ActiveRecord) parser built on tree-sitter-ruby."""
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

RUBY_COMMENTS = frozenset({"comment"})
RUBY_ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "options"}

RUBY_GRAMMAR = TokenGrammar(
    if_types=frozenset({"if", "unless", "conditional", "case"}),
    loop_types=frozenset({"for", "while", "until", "do_block", "block"}),
    ret_types=frozenset({"return"}),
    assign_types=frozenset({"assignment"}),
    aug_assign_types=frozenset({"operator_assignment"}),
    call_types=frozenset({"call"}),
    bin_types=frozenset({"binary"}),
    unary_types=frozenset({"unary"}),
    attr_types=frozenset(),
    index_types=frozenset({"element_reference"}),
    num_types=frozenset({"integer", "float"}),
    str_types=frozenset({"string", "simple_symbol", "heredoc_body"}),
    bool_types=frozenset({"true", "false"}),
    null_types=frozenset({"nil"}),
    var_types=frozenset({"identifier", "instance_variable", "class_variable", "self"}),
    skip_types=frozenset({"comment"}),
    throw_types=frozenset(),
    try_types=frozenset({"begin", "rescue"}),
    break_types=frozenset({"break"}),
    cont_types=frozenset({"next"}),
)

_STR_RE = re.compile(r"""['"]([^'"]*)['"]""")
_SYM_RE = re.compile(r":([A-Za-z_]\w*)")


@lru_cache(maxsize=1)
def _parser() -> Parser:
    import tree_sitter_ruby as m
    return Parser(Language(m.language()))


def structural_tokens(node: Node | None) -> list[str]:
    return build_structural_tokens(node, RUBY_GRAMMAR)


def _pluralize_simple(name: str) -> str:
    low = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
    if low.endswith("y") and not low.endswith(("ay", "ey", "iy", "oy", "uy")):
        return low[:-1] + "ies"
    if low.endswith(("s", "x", "z", "ch", "sh")):
        return low + "es"
    return low + "s"


def parse_ruby(path: str, source: str) -> FileFacts:
    facts = FileFacts(path=path, lang="ruby", is_server=True)
    tree = _parser().parse(source.encode("utf-8"))
    facts.has_syntax_error = tree.root_node.has_error
    facts.syntax_errors = collect_tree_syntax_errors(tree.root_node)
    ignore_lines, blank_or_comment = collect_tree_ignore_lines(tree.root_node, source, RUBY_COMMENTS)
    route_idx = [0]

    def scan_usage(n: Node, usage: Usage, owner_func: str | None) -> None:
        t = n.type
        if t == "call":
            recv = ts_text(n.child_by_field_name("receiver"))
            mname = ts_text(n.child_by_field_name("method"))
            args_n = n.child_by_field_name("arguments")
            args = [a for a in (args_n.named_children if args_n else []) if a.type not in RUBY_COMMENTS]
            full = f"{recv}.{mname}" if recv else mname
            if full:
                usage.calls.add(full)
            if recv:
                usage.props.add(mname.lower())
            # Imports: require / require_relative
            if mname in ("require", "require_relative") and args:
                spec = unquote_str(ts_text(args[0]))
                if spec:
                    if mname == "require_relative" and not spec.startswith("."):
                        spec = "./" + spec
                    facts.imports.append(ImportFacts(spec=spec, names=[], module_alias=spec.rsplit("/", 1)[-1], line=ts_line(n)))
            # ENV.fetch("KEY") / ENV.[]
            elif recv == "ENV" and mname in ("fetch", "[]") and args:
                key = unquote_str(ts_text(args[0]))
                if key:
                    usage.env.setdefault(key, ts_line(n))
            # Sinatra / Rails routes: get "/api/users/:id" do ... end  OR  get "/users", to: "users#index"
            elif mname in RUBY_ROUTE_METHODS and args:
                rpath = unquote_str(ts_text(args[0]))
                if rpath.startswith("/"):
                    block = n.child_by_field_name("block")
                    handler = owner_func
                    if len(args) > 1:
                        tm = re.search(r"""['"]([A-Za-z_]\w*)#([A-Za-z_]\w*)['"]""", ts_text(args[1]))
                        if tm:
                            handler = f"{tm.group(1).title()}Controller.{tm.group(2)}"
                    if block is not None and owner_func is None:
                        route_idx[0] += 1
                        hname = f"route_{mname}_{route_idx[0]}"
                        ff = FuncFacts(
                            qualname=hname,
                            name=hname,
                            line=ts_line(n),
                            end_line=n.end_point[0] + 1,
                            tokens=structural_tokens(block),
                            ignore_clones=has_ignore_comment(n, ignore_lines, blank_or_comment),
                        )
                        scan_usage(block, ff.usage, hname)
                        facts.functions.append(ff)
                        facts.routes.append(RouteFacts(mname.upper(), rpath, hname, ts_line(n)))
                        return
                    facts.routes.append(RouteFacts(mname.upper(), rpath, handler, ts_line(n)))
            elif mname == "resources" and args:
                sm = _SYM_RE.search(ts_text(args[0]))
                if sm:
                    res = sm.group(1)
                    facts.routes.append(RouteFacts("GET", f"/{res}", owner_func, ts_line(n)))
                    facts.routes.append(RouteFacts("POST", f"/{res}", owner_func, ts_line(n)))
        elif t == "element_reference":
            txt = ts_text(n)
            if txt.startswith("ENV["):
                sm = _STR_RE.search(txt)
                if sm and sm.group(1):
                    usage.env.setdefault(sm.group(1), ts_line(n))
        elif t in ("string", "heredoc_body"):
            s = unquote_str(ts_text(n))
            if len(s) > 10 and looks_like_sql(s):
                usage.sql.append((s, ts_line(n)))

        for c in n.named_children:
            if c.type not in ("class", "module", "method", "singleton_method"):
                scan_usage(c, usage, owner_func)

    def handle_method(mnode: Node, owner_cls: str | None) -> None:
        mname = ts_text(mnode.child_by_field_name("name"))
        if not mname:
            return
        qual = f"{owner_cls}.{mname}" if owner_cls else mname
        body = mnode.child_by_field_name("body")
        ff = FuncFacts(
            qualname=qual,
            name=mname,
            line=ts_line(mnode),
            end_line=mnode.end_point[0] + 1,
            tokens=structural_tokens(body),
            ignore_clones=has_ignore_comment(mnode, ignore_lines, blank_or_comment),
        )
        if body is not None:
            scan_usage(body, ff.usage, qual)
        facts.functions.append(ff)

    def walk(container: Node, owner_cls: str | None = None) -> None:
        for child in container.named_children:
            ct = child.type
            if ct in ("class", "module"):
                cname = ts_text(child.child_by_field_name("name"))
                full_cls = f"{owner_cls}.{cname}" if (owner_cls and cname) else (cname or owner_cls)
                super_txt = ts_text(child.child_by_field_name("superclass"))
                is_ar = ct == "class" and any(b in super_txt for b in ("ApplicationRecord", "ActiveRecord::Base"))
                table_name: str | None = _pluralize_simple(cname) if (is_ar and cname) else None

                body = child.child_by_field_name("body")
                if body is not None:
                    for sub in body.named_children:
                        if sub.type == "assignment" and "table_name" in ts_text(sub.child_by_field_name("left")):
                            sm = _STR_RE.search(ts_text(sub.child_by_field_name("right")))
                            if sm and sm.group(1):
                                table_name = sm.group(1).lower()
                    walk(body, owner_cls=full_cls)

                if table_name and cname:
                    facts.orm_models.append((table_name, ts_line(child), []))
                    facts.orm_class_tables[cname] = table_name
            elif ct in ("method", "singleton_method"):
                handle_method(child, owner_cls)
            else:
                scan_usage(child, facts.module, owner_cls)

    walk(tree.root_node)
    return facts
