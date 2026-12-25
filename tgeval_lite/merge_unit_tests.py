#!/usr/bin/env python3
"""Spec 02 - merge a Lite row's unit outputs into one merged_test.py per arm.

Arms:
  ready : results/<id>/units/*.py      - accepted test_code (post-repair)
  raw   : results/<id>/raw_units/*.py  - first raw model answer per unit

Ordering: units are merged in chunk_manifest.json order (chunk index, then
unit position). Files not covered by the manifest are appended last, sorted
by filename, and listed under "unplanned_units".

Per-unit gate (a failing unit is excluded and recorded, the row survives):
  * ast.parse must succeed (raw answers have markdown fences stripped first)
  * pyflakes must report no hard errors (undefined names, undefined locals,
    duplicate arguments, return/yield outside function, ...); style findings
    are kept as warnings

Merge transform (deterministic, manifest order):
  * `from __future__ import ...` is hoisted to the top of the merged file
  * a definition identical (ast.dump) to an earlier one is dropped; only
    top-level def/class/import/assign statements may be dropped
  * a colliding name is renamed to `<name>__lite<N>` and every reference that
    resolves to module scope inside that unit is rewritten (scope-aware:
    params, locals, class bodies and comprehension targets are respected);
    test logic and assertions are never touched
  * import collisions are resolved with `as` aliases, or `__import__()` for
    dotted imports whose bound top-level package would be clobbered

Merged-file gate: the merged file must ast.parse and pyflakes must report no
hard errors. ok=false only when the merged file fails or no eligible unit
survives. units_count is pinned to the manifest's planned unit_count.

Outputs results/merged_<arm>/<id>/{merged_test.py,merge_report.json}, which is
exactly what `handoff.py pack` copies into the bundle.

Run from the repository root:
    python tgeval_lite/merge_unit_tests.py --results Ai_project/lite-local/results [--ids a,b]
"""
import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ARMS = {
    "ready": "units",
    "raw": "raw_units",
}
FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL)
UNIT_HEADER = re.compile(r"^#\s*unit:\s*(\S+)", re.MULTILINE)
FILE_UNIT = re.compile(r"^(\d+)_(\d+)\.py$")

# pyflakes message classes that make a unit unusable (undefined names and
# other hard errors). Everything else (unused imports, redefinitions, ...)
# is a style warning: expected, since every unit carries its own imports.
PROBLEM_MSG = {
    "UndefinedName", "UndefinedLocal", "UndefinedExport",
    "DuplicateArgument", "ReturnOutsideFunction", "YieldOutsideFunction",
    "BreakOutsideLoop", "ContinueOutsideLoop", "DefaultExceptNotLast",
    "ForwardAnnotationSyntaxError", "DoctestSyntaxError",
    "ImportStarNotPermitted", "LazyImportNotAtModuleScope",
    "LazyImportStarNotPermitted", "TooManyExpressionsInStarredAssignment",
    "TwoStarredExpressions",
}

# binding kinds whose statement may be removed entirely on an exact duplicate
# (they have no side effects beyond the binding itself)
DROPPABLE = {"def", "class", "pkgimport", "importas", "fromimport",
             "assign", "annassign"}


def unit_id_of(text, fallback):
    m = UNIT_HEADER.search(text)
    return m.group(1) if m else fallback


def extract_code(text):
    """Raw model answer -> python source: prefer fenced blocks, else the text."""
    blocks = FENCE.findall(text or "")
    if blocks:
        return max(blocks, key=len).strip("\n")
    return (text or "").strip("\n")


def _pyflakes_inproc(tree, filename):
    try:
        from pyflakes import checker as _checker
    except ImportError:
        return None
    checker = _checker.Checker(tree, filename=str(filename))
    problems, warnings = [], []
    for msg in checker.messages:
        (problems if type(msg).__name__ in PROBLEM_MSG else warnings).append(str(msg))
    return problems, warnings


def _pyflakes_subproc(path):
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pyflakes", str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [], ["pyflakes unavailable"]
    problems, warnings = [], []
    for line in (proc.stdout + proc.stderr).splitlines():
        m = re.match(r".*?:(\d+):\d+:\s+([A-Z]\d*)\s+(.*)", line)
        if not m:
            continue
        (problems if m.group(2).startswith(("F82", "E9")) else warnings).append(line.strip())
    return problems, warnings


def pyflakes_check(tree, path):
    """-> (problems, warnings); falls back to the CLI when pyflakes is missing."""
    gate = _pyflakes_inproc(tree, path)
    if gate is not None:
        return gate
    problems, warnings = _pyflakes_subproc(path)
    return problems, warnings + ["pyflakes ran as subprocess fallback"]


# --------------------------------------------------------------------------
# scope analysis (decides whether a Name resolves to the module namespace)
# --------------------------------------------------------------------------

class _Scope:
    __slots__ = ("kind", "parent", "bound", "glob", "nonloc")

    def __init__(self, kind, parent):
        self.kind = kind
        self.parent = parent
        self.bound = set()
        self.glob = set()
        self.nonloc = set()


def _target_names(expr):
    """Name nodes bound by an assignment/for/with target expression."""
    out = []
    if isinstance(expr, ast.Name):
        out.append(expr)
    elif isinstance(expr, (ast.Tuple, ast.List)):
        for e in expr.elts:
            out += _target_names(e)
    elif isinstance(expr, ast.Starred):
        out += _target_names(expr.value)
    return out


def _match_bindings(pattern):
    names = []
    for node in ast.walk(pattern):
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name and node.name != "_":
            names.append(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest and node.rest != "_":
            names.append(node.rest)
    return names


def _expr_bind_names(node):
    """Names bound by walrus assignments, skipping nested scopes."""
    names = []
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(cur, ast.NamedExpr) and isinstance(cur.target, ast.Name):
            names.append(cur.target.id)
        stack.extend(ast.iter_child_nodes(cur))
    return names


def _collect_scope(stmts, scope):
    """Fill scope.bound/glob/nonloc from statements living directly in it."""
    for st in stmts:
        scope.bound.update(_expr_bind_names(st))
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope.bound.add(st.name)
        elif isinstance(st, ast.Assign):
            for t in st.targets:
                scope.bound.update(n.id for n in _target_names(t))
        elif isinstance(st, (ast.AnnAssign, ast.AugAssign)):
            scope.bound.update(n.id for n in _target_names(st.target))
        elif isinstance(st, ast.Import):
            for a in st.names:
                scope.bound.add(a.asname or a.name.split(".")[0])
        elif isinstance(st, ast.ImportFrom):
            for a in st.names:
                if a.name != "*":
                    scope.bound.add(a.asname or a.name)
        elif isinstance(st, ast.Global):
            scope.glob.update(st.names)
        elif isinstance(st, ast.Nonlocal):
            scope.nonloc.update(st.names)
        elif isinstance(st, (ast.If, ast.While)):
            _collect_scope(st.body, scope)
            _collect_scope(st.orelse, scope)
        elif isinstance(st, (ast.For, ast.AsyncFor)):
            scope.bound.update(n.id for n in _target_names(st.target))
            _collect_scope(st.body, scope)
            _collect_scope(st.orelse, scope)
        elif isinstance(st, (ast.With, ast.AsyncWith)):
            for item in st.items:
                if item.optional_vars is not None:
                    scope.bound.update(n.id for n in _target_names(item.optional_vars))
            _collect_scope(st.body, scope)
        elif isinstance(st, ast.Try) or (hasattr(ast, "TryStar") and isinstance(st, ast.TryStar)):
            _collect_scope(st.body, scope)
            for h in st.handlers:
                if h.name:
                    scope.bound.add(h.name)
                _collect_scope(h.body, scope)
            _collect_scope(st.orelse, scope)
            _collect_scope(st.finalbody, scope)
        elif hasattr(ast, "Match") and isinstance(st, ast.Match):
            for case in st.cases:
                scope.bound.update(_match_bindings(case.pattern))
                _collect_scope(case.body, scope)


def _arg_names(arguments):
    names = [a.arg for a in arguments.posonlyargs + arguments.args + arguments.kwonlyargs]
    if arguments.vararg:
        names.append(arguments.vararg.arg)
    if arguments.kwarg:
        names.append(arguments.kwarg.arg)
    return names


def _walk_scopes(node, scope):
    """Tag every node with its innermost scope and build child scopes."""
    node._scope = scope
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for d in node.decorator_list:
            _walk_scopes(d, scope)
        _walk_scopes(node.args, scope)
        if node.returns is not None:
            _walk_scopes(node.returns, scope)
        inner = _Scope("function", scope)
        _collect_scope(node.body, inner)
        inner.bound.update(_arg_names(node.args))
        node._own_scope = inner
        for st in node.body:
            _walk_scopes(st, inner)
        return
    if isinstance(node, ast.ClassDef):
        for d in node.decorator_list:
            _walk_scopes(d, scope)
        for b in node.bases:
            _walk_scopes(b, scope)
        for k in node.keywords:
            _walk_scopes(k.value, scope)
        inner = _Scope("class", scope)
        _collect_scope(node.body, inner)
        for st in node.body:
            _walk_scopes(st, inner)
        return
    if isinstance(node, ast.Lambda):
        _walk_scopes(node.args, scope)
        inner = _Scope("lambda", scope)
        inner.bound.update(_arg_names(node.args))
        node._own_scope = inner
        _walk_scopes(node.body, inner)
        return
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        inner = _Scope("comp", scope)
        for gen in node.generators:
            inner.bound.update(n.id for n in _target_names(gen.target))
        if node.generators:
            _walk_scopes(node.generators[0].iter, scope)
        for i, gen in enumerate(node.generators):
            if i:
                _walk_scopes(gen.iter, inner)
            _walk_scopes(gen.target, inner)
            for cond in gen.ifs:
                _walk_scopes(cond, inner)
        if isinstance(node, ast.DictComp):
            _walk_scopes(node.key, inner)
            _walk_scopes(node.value, inner)
        else:
            _walk_scopes(node.elt, inner)
        return
    for child in ast.iter_child_nodes(node):
        _walk_scopes(child, scope)


def _resolves_to_module(scope, name):
    """True when a Load of `name` at `scope` reaches the module namespace."""
    cur = scope
    nonlocal_seen = False
    while cur is not None:
        if cur.kind == "module":
            return not nonlocal_seen
        if cur.kind in ("function", "lambda", "comp"):
            if name in cur.glob:
                return not nonlocal_seen
            if name in cur.nonloc:
                nonlocal_seen = True
            elif name in cur.bound:
                return False
        elif cur.kind == "class":
            # Class namespaces are visible only to code written directly in
            # the class body; nested scopes skip them (Python rules).
            if cur is scope and name in cur.bound and name not in cur.nonloc:
                return False
        cur = cur.parent
    return not nonlocal_seen


def _binding_scope(scope, name):
    """The innermost scope that binds `name` for a reference at `scope`.

    Returns the _Scope, the string "module", or None when unbound/nonlocal.
    """
    cur = scope
    nonlocal_seen = False
    while cur is not None:
        if cur.kind == "module":
            return None if nonlocal_seen else "module"
        if cur.kind in ("function", "lambda", "comp"):
            if name in cur.glob:
                return "module"
            if name in cur.nonloc:
                nonlocal_seen = True
            elif name in cur.bound:
                return cur
        elif cur.kind == "class":
            if cur is scope and name in cur.bound and name not in cur.nonloc:
                return cur
        cur = cur.parent
    return None


# --------------------------------------------------------------------------
# top-level (module-scope) binding extraction
# --------------------------------------------------------------------------

def _is_fixture(node):
    """True for @pytest.fixture / @fixture / @pytest.fixture(...) defs."""
    for d in node.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Name) and target.id == "fixture":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "fixture":
            return True
    return False


def _scan_bindings(stmts, top_ids):
    """Module-scope bindings in source order. `top` marks direct module stmts."""
    out = []

    def add(name, kind, sig, stmt, **kw):
        out.append(dict(name=name, kind=kind, sig=sig, stmt=stmt,
                        top=id(stmt) in top_ids, **kw))

    def scan(body):
        for st in body:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                add(st.name, "def", ast.dump(st), st, fixture=_is_fixture(st))
            elif isinstance(st, ast.ClassDef):
                add(st.name, "class", ast.dump(st), st)
            elif isinstance(st, ast.Assign):
                sig = ast.dump(st)
                for t in st.targets:
                    for n in _target_names(t):
                        add(n.id, "assign", sig, st, targets=[n])
            elif isinstance(st, ast.AnnAssign):
                for n in _target_names(st.target):
                    add(n.id, "annassign", ast.dump(st), st, targets=[n])
            elif isinstance(st, ast.AugAssign):
                for n in _target_names(st.target):
                    add(n.id, "augassign", ast.dump(st), st, targets=[n])
            elif isinstance(st, ast.Import):
                for a in st.names:
                    bound = a.asname or a.name.split(".")[0]
                    kind = "importas" if a.asname else "pkgimport"
                    add(bound, kind, ("imp", a.name, a.asname), st, alias=a)
            elif isinstance(st, ast.ImportFrom):
                for a in st.names:
                    if a.name != "*":
                        add(a.asname or a.name, "fromimport",
                            ("from", st.module, a.name), st, alias=a)
            elif isinstance(st, (ast.If, ast.While)):
                scan(st.body)
                scan(st.orelse)
            elif isinstance(st, (ast.For, ast.AsyncFor)):
                for n in _target_names(st.target):
                    add(n.id, "other", ast.dump(st), st, targets=[n])
                scan(st.body)
                scan(st.orelse)
            elif isinstance(st, (ast.With, ast.AsyncWith)):
                for item in st.items:
                    if item.optional_vars is not None:
                        for n in _target_names(item.optional_vars):
                            add(n.id, "other", ast.dump(st), st, targets=[n])
                scan(st.body)
            elif isinstance(st, ast.Try) or (hasattr(ast, "TryStar") and isinstance(st, ast.TryStar)):
                scan(st.body)
                for h in st.handlers:
                    if h.name:
                        add(h.name, "other", ast.dump(st), st, handler=h)
                    scan(h.body)
                scan(st.orelse)
                scan(st.finalbody)
            elif hasattr(ast, "Match") and isinstance(st, ast.Match):
                for case in st.cases:
                    for nm in _match_bindings(case.pattern):
                        if nm != "_":
                            add(nm, "other", ast.dump(st), st, rewritable=False)
                    scan(case.body)

    scan(list(stmts))
    return out


# --------------------------------------------------------------------------
# merge transform
# --------------------------------------------------------------------------

class _Merger:
    """Deterministic cross-unit dedup/rename state for one row+arm."""

    def __init__(self):
        self.defined = {}   # name -> {"sig","kind","pkg"}
        self.futures = {}   # __future__ feature -> None (insertion ordered)
        self.seq = 0
        self.deduped = 0
        self.renames = {}   # uid -> {old: new}
        self.problems = []

    def _new_name(self, name):
        self.seq += 1
        return f"{name}__lite{self.seq}"

    def _compatible_import(self, name, sig):
        """`import a.b` and `import a.c` both bind the top package `a`; keeping
        both preserves side effects and rebinds the same object."""
        prev = self.defined.get(name)
        return (prev is not None and prev["kind"] == "pkgimport"
                and prev.get("pkg") == sig[1].split(".")[0])

    def decide(self, b):
        """-> 'keep' | 'drop' | 'rename' | 'compat' """
        name = b["name"]
        prev = self.defined.get(name)
        if prev is None:
            pkg = b["sig"][1].split(".")[0] if b["kind"] == "pkgimport" else None
            self.defined[name] = {"sig": b["sig"], "kind": b["kind"], "pkg": pkg}
            return "keep"
        if prev["sig"] == b["sig"]:
            if b["kind"] in DROPPABLE and b["top"]:
                self.deduped += 1
                return "drop"
            return "rename"
        if b["kind"] == "pkgimport" and self._compatible_import(name, b["sig"]):
            return "compat"
        if not b.get("rewritable", True):
            self.problems.append(f"unresolved name collision on '{name}'")
            return "keep"
        return "rename"

    def apply(self, tree, uid):
        """Decide + apply dedup/rename. -> ({old: new}, {old: new} fixtures)."""
        top_ids = {id(st) for st in tree.body}
        bindings = _scan_bindings(tree.body, top_ids)

        # group bindings per statement, preserving first-seen order
        stmt_order, by_stmt = [], {}
        for b in bindings:
            if id(b["stmt"]) not in by_stmt:
                by_stmt[id(b["stmt"])] = []
                stmt_order.append(b["stmt"])
            by_stmt[id(b["stmt"])].append(b)

        unit_renames = {}
        fixture_renames = {}
        drop_ids = set()
        import_rewrites = {}

        for stmt in stmt_order:
            blist = by_stmt[id(stmt)]
            decisions = [(b, self.decide(b)) for b in blist]
            if all(d == "drop" for _, d in decisions):
                drop_ids.add(id(stmt))
                continue

            stmt_renames = {}
            for b, d in decisions:
                if d != "rename":
                    continue
                new = self._new_name(b["name"])
                unit_renames[b["name"]] = new
                stmt_renames[b["name"]] = new
                if b.get("fixture"):
                    fixture_renames[b["name"]] = new
                if b["kind"] in ("pkgimport", "importas", "fromimport"):
                    continue  # handled at alias level below
                if b.get("handler") is not None:
                    b["handler"].name = new
                for t in b.get("targets", []):
                    t.id = new

            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for old, new in stmt_renames.items():
                    stmt.name = new
            elif isinstance(stmt, ast.Import):
                kept, rewrites = [], []
                for a in stmt.names:
                    bound = a.asname or a.name.split(".")[0]
                    d = next((d for b, d in decisions if b.get("alias") is a), "keep")
                    if d == "drop":
                        continue
                    if d == "rename":
                        new = stmt_renames[bound]
                        if a.asname or "." not in a.name:
                            a.asname = new
                            kept.append(a)
                        else:
                            # `import a.b.c` would clobber an existing `a`;
                            # __import__ returns the top package unbound-safe
                            rewrite = ast.Assign(
                                targets=[ast.Name(id=new, ctx=ast.Store())],
                                value=ast.Call(
                                    func=ast.Name(id="__import__", ctx=ast.Load()),
                                    args=[ast.Constant(value=a.name)], keywords=[]))
                            rewrite = ast.copy_location(rewrite, stmt)
                            ast.fix_missing_locations(rewrite)
                            rewrites.append(rewrite)
                    else:
                        kept.append(a)
                if rewrites or len(kept) != len(stmt.names):
                    import_rewrites[id(stmt)] = (kept, rewrites)
            elif isinstance(stmt, ast.ImportFrom):
                kept = []
                for a in stmt.names:
                    if a.name == "*":
                        kept.append(a)
                        continue
                    bound = a.asname or a.name
                    d = next((d for b, d in decisions if b.get("alias") is a), "keep")
                    if d == "drop":
                        continue
                    if d == "rename":
                        a.asname = stmt_renames[bound]
                    kept.append(a)
                if kept:
                    stmt.names = kept
                else:
                    drop_ids.add(id(stmt))

        if unit_renames:
            self.renames.setdefault(uid, {}).update(unit_renames)

        # rebuild module body: drops + import rewrites (top-level only)
        new_body = []
        for stmt in tree.body:
            if id(stmt) in drop_ids:
                continue
            if id(stmt) in import_rewrites:
                kept, rewrites = import_rewrites[id(stmt)]
                if kept:
                    stmt.names = kept
                    new_body.append(stmt)
                new_body.extend(rewrites)
                continue
            new_body.append(stmt)
        tree.body = new_body
        return unit_renames, fixture_renames


def _rename_loads(tree, unit_renames):
    """Rewrite Name(Load/Del) nodes that resolve to the module namespace."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Load, ast.Del)):
            scope = getattr(node, "_scope", None)
            if (scope is not None and node.id in unit_renames
                    and _resolves_to_module(scope, node.id)):
                node.id = unit_renames[node.id]


def _hoist_futures(tree, merger):
    body = []
    changed = False
    for st in tree.body:
        if isinstance(st, ast.ImportFrom) and st.module == "__future__":
            for a in st.names:
                merger.futures.setdefault(a.name, None)
            changed = True
            continue
        body.append(st)
    if changed:
        tree.body = body
    return changed


UNIT_HEADER_LINE = re.compile(r"^#\s*unit:\s*(\S+)\s+\((.+)\)\s*$")


def _unit_line_ranges(merged):
    """-> ([(uid, label, start_line, end_line)], {uid: [start, end]}) from the
    `# unit:` headers merge_arm emits (1-based, end inclusive)."""
    lines = merged.splitlines()
    heads = []
    for i, line in enumerate(lines):
        m = UNIT_HEADER_LINE.match(line)
        if m and i > 0 and lines[i - 1].startswith("# ─"):
            heads.append((i - 1, m.group(1), m.group(2)))   # start at the ─ separator
    blocks, ranges = [], {}
    for k, (start0, uid, label) in enumerate(heads):
        end0 = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
        start, end = start0 + 1, end0                     # 1-based, end inclusive-ish
        blocks.append((uid, label, start, end))
        ranges[uid] = [start, end]
    return blocks, ranges


def _block_of(blocks, lineno):
    for uid, label, start, end in blocks:
        if start <= lineno <= end:
            return uid, label
    return None, None


def _iter_defs(node, prefix=()):
    """Top-level defs/classes plus methods of top-level classes, with qualified names."""
    for child in getattr(node, "body", []):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield child, "::".join(prefix + (child.name,))
        elif isinstance(child, ast.ClassDef):
            yield child, "::".join(prefix + (child.name,))
            yield from _iter_defs(child, prefix + (child.name,))


def _source_map(merged_tree, merged, merger):
    """final qualified name -> {unit_id, file, lines[, renamed_from]} for every
    def/class that landed in merged_test.py (what pytest will collect)."""
    blocks, unit_ranges = _unit_line_ranges(merged)
    renamed = {new: (uid, old) for uid, m in merger.renames.items()
               for old, new in m.items()}
    out = {}
    for node, qname in _iter_defs(merged_tree):
        uid, label = _block_of(blocks, node.lineno)
        if uid is None:
            continue
        entry = {"unit_id": uid, "file": label,
                 "lines": [node.lineno, node.end_lineno or node.lineno]}
        hit = renamed.get(node.name)
        if hit and hit[0] == uid:
            entry["renamed_from"] = hit[1]
        out[qname] = entry
    return out, unit_ranges


def _test_names(tree):
    return [n.name for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def _param_names(arguments):
    names = {a.arg for a in arguments.posonlyargs + arguments.args + arguments.kwonlyargs}
    if arguments.vararg:
        names.add(arguments.vararg.arg)
    if arguments.kwarg:
        names.add(arguments.kwarg.arg)
    return names


def _rename_fixture_params(tree, fixture_renames):
    """pytest injects fixtures by parameter name: when this unit's fixture was
    renamed, same-unit functions taking that parameter name must follow it or
    they would silently receive the earlier unit's fixture."""
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        own = getattr(node, "_own_scope", None)
        if own is None:
            continue
        params = _param_names(node.args)
        for old, new in fixture_renames.items():
            if old not in params:
                continue
            # rename the parameter itself
            for a in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                      + ([node.args.vararg] if node.args.vararg else [])
                      + ([node.args.kwarg] if node.args.kwarg else [])):
                if a.arg == old:
                    a.arg = new
            # rename every reference that resolves to this function's scope
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and sub.id == old:
                    sc = getattr(sub, "_scope", None)
                    if sc is not None and _binding_scope(sc, old) is own:
                        sub.id = new


def transform_unit(text, tree, uid, merger):
    """-> (source_text_or_None, tests_map). None = nothing emitted."""
    deduped_before = merger.deduped
    modified = _hoist_futures(tree, merger)
    renames, fixture_renames = merger.apply(tree, uid)
    if renames or merger.deduped != deduped_before:
        modified = True
    if not tree.body:
        return None, {}
    if renames or fixture_renames:
        module = _Scope("module", None)
        _collect_scope(tree.body, module)
        _walk_scopes(tree, module)
        if renames:
            _rename_loads(tree, renames)
        if fixture_renames:
            _rename_fixture_params(tree, fixture_renames)
    tests = {n: uid for n in _test_names(tree)
             if n.startswith("test") or n[:1].isupper()}
    return (ast.unparse(tree) if modified else text), tests


# --------------------------------------------------------------------------
# row merge
# --------------------------------------------------------------------------

def _file_unit_id(path, manifest):
    """Best-effort unit id for a unit file (filename encodes chunk/position)."""
    m = FILE_UNIT.match(path.name)
    if m and manifest:
        try:
            chunk = next(c for c in manifest.get("chunks", [])
                         if c.get("index") == int(m.group(1)))
            return chunk["units"][int(m.group(2))]
        except (IndexError, KeyError, TypeError, ValueError, StopIteration):
            pass
    try:
        return unit_id_of(path.read_text(encoding="utf-8", errors="replace"), path.stem)
    except OSError:
        return path.stem


def _unit_order(row_dir, src_dir):
    """-> ([(unit_id, Path|None)], planned_count, unplanned_uids)."""
    manifest = None
    mf = row_dir / "chunk_manifest.json"
    if mf.exists():
        try:
            manifest = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = None
    summary = {}
    sf = row_dir / "records_summary.json"
    if sf.exists():
        try:
            for rec in json.loads(sf.read_text(encoding="utf-8")):
                summary[rec.get("unit_id")] = rec.get("file")
        except (OSError, ValueError, AttributeError):
            pass

    files = {p.name: p for p in src_dir.glob("*.py")} if src_dir.is_dir() else {}
    header_uid = {}
    for name, p in files.items():
        try:
            header_uid[name] = unit_id_of(p.read_text(encoding="utf-8", errors="replace"), p.stem)
        except OSError:
            header_uid[name] = p.stem

    ordered, seen = [], set()
    if manifest:
        for chunk in manifest.get("chunks", []):
            for uid in chunk.get("units", []):
                fname = summary.get(uid)
                if fname in files and fname not in seen:
                    ordered.append((uid, files[fname]))
                    seen.add(fname)
                    continue
                cand = next((n for n, u in sorted(header_uid.items())
                             if u == uid and n not in seen), None)
                if cand:
                    ordered.append((uid, files[cand]))
                    seen.add(cand)
                else:
                    ordered.append((uid, None))
    unplanned = []
    for name in sorted(files):
        if name not in seen:
            uid = _file_unit_id(files[name], manifest)
            ordered.append((uid, files[name]))
            unplanned.append(uid)
            seen.add(name)

    planned = int(manifest.get("unit_count", len(ordered))) if manifest else len(ordered)
    return ordered, planned, unplanned, manifest


def merge_arm(row_dir, arm, out_root):
    src_dir = row_dir / ARMS[arm]
    ordered, planned, unplanned, manifest = _unit_order(row_dir, src_dir)

    merger = _Merger()
    problems, warnings = [], []
    tests, emitted = {}, []
    included = excluded = 0
    empty_row = bool(manifest) and (manifest.get("unit_count") == 0
                                    or manifest.get("no_output_reason") == "no_eligible_units")

    for uid, path in ordered:
        label = path.name if path else uid
        if path is None:
            excluded += 1
            problems.append(f"{uid}: missing unit output")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if arm == "raw":
            text = extract_code(text)
        uid = unit_id_of(text, uid)
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            excluded += 1
            problems.append(f"{label}: syntax error ({exc.msg})")
            continue
        unit_problems, unit_warnings = pyflakes_check(tree, path)
        warnings.extend(f"{label}: {w}" for w in unit_warnings)
        if unit_problems:
            excluded += 1
            problems.extend(f"{label}: {p}" for p in unit_problems)
            continue
        source, unit_tests = transform_unit(text, tree, uid, merger)
        tests.update(unit_tests)
        if source is None:
            continue
        included += 1
        emitted.append((uid, label, source))

    out = out_root / row_dir.name
    out.mkdir(parents=True, exist_ok=True)

    base = {
        "arm": arm,
        "units_count": planned,
        "units": included,
        "units_included": included,
        "units_excluded": excluded,
        "units_deduped": merger.deduped,
        "empty": empty_row,
        "skipped": excluded,
        "problems": problems,
        "warnings": warnings,
        "tests": tests,
        "renames": merger.renames,
        "unplanned_units": unplanned,
    }

    if not emitted:
        report = dict(base, ok=empty_row, unit_source_map={}, unit_line_ranges={},
                      problems=problems or (["no mergeable units"] if not empty_row else []))
        (out / "merge_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return out

    parts = [
        "# Merged by tgeval_lite/merge_unit_tests.py — do not edit",
        f"# arm: {arm} | row: {row_dir.name} | units: {included} | planned: {planned}",
        "",
    ]
    if merger.futures:
        parts.append("from __future__ import " + ", ".join(merger.futures))
        parts.append("")
    for uid, label, source in emitted:
        parts += ["# " + "─" * 45, f"# unit: {uid}  ({label})", source.strip("\n"), ""]
    merged = "\n".join(parts) + "\n"

    merged_path = out / "merged_test.py"
    merged_path.write_text(merged, encoding="utf-8", newline="\n")

    try:
        merged_tree = ast.parse(merged)
        parse_error = None
    except SyntaxError as exc:
        merged_tree, parse_error = None, f"merged file does not parse: {exc.msg}"

    if parse_error:
        m_problems, m_warnings = [parse_error], []
    else:
        m_problems, m_warnings = pyflakes_check(merged_tree, merged_path)
    warnings.extend(f"merged: {w}" for w in m_warnings)
    problems.extend(f"merged: {p}" for p in m_problems)

    source_map, unit_ranges = {}, {}
    if merged_tree is not None:
        try:
            source_map, unit_ranges = _source_map(merged_tree, merged, merger)
        except Exception:
            source_map, unit_ranges = {}, {}

    ok = parse_error is None and not m_problems and included > 0
    report = dict(base, ok=ok, unit_source_map=source_map, unit_line_ranges=unit_ranges)
    (out / "merge_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results", required=True)
    ap.add_argument("--arms", default="ready,raw")
    ap.add_argument("--ids", help="comma-separated subset of row ids")
    a = ap.parse_args()

    results = Path(a.results)
    wanted = set(a.ids.split(",")) if a.ids else None
    arms = [x.strip() for x in a.arms.split(",") if x.strip()]
    done = []
    for row_dir in sorted(results.iterdir()):
        if not row_dir.is_dir() or row_dir.name.startswith("merged_"):
            continue
        if wanted and row_dir.name not in wanted:
            continue
        if not any((row_dir / d).is_dir() for d in ARMS.values()):
            continue
        for arm in arms:
            out = merge_arm(row_dir, arm, results / f"merged_{arm}")
            if out is not None:
                done.append((row_dir.name, arm, out))
    for rid, arm, out in done:
        rep = json.loads((out / "merge_report.json").read_text())
        print(f"{rid} [{arm}] ok={rep['ok']} units={rep.get('units', 0)}/"
              f"{rep.get('units_count', 0)} excluded={rep.get('units_excluded', 0)} "
              f"problems={len(rep['problems'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
