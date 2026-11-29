"""Extract boundary hints from the stored body, without importing user code."""
import ast
import textwrap

from ..statuses import SkipReason


def _targets(node):
    if isinstance(node, (ast.If, ast.IfExp, ast.While)):
        yield "branch", node.test
    elif isinstance(node, ast.Match):
        yield "branch", node.subject
    elif isinstance(node, ast.Compare):
        membership = any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)
        yield "membership" if membership else "comparison", node
    elif isinstance(node, ast.Raise):
        yield "exception", node
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"min", "max"}:
        yield "boundary", node


def edge_hints(body):
    """Return (source-ordered hints, skip reason). The caller supplies one unit body."""
    if not isinstance(body, str) or not body.strip():
        return [], SkipReason.BODY_TRUNCATED
    try:
        tree = ast.parse(textwrap.dedent(body))
    except (SyntaxError, ValueError, RecursionError):
        return [], SkipReason.BODY_TRUNCATED

    matches = []
    remaining = [tree]
    while remaining:
        node = remaining.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        for kind, target in _targets(node):
            matches.append((target.lineno, target.col_offset, kind, target))
        remaining.extend(reversed(list(ast.iter_child_nodes(node))))
    matches.sort(key=lambda item: item[:2])
    hints = [{"kind": kind, "expression": ast.unparse(target)} for _, _, kind, target in matches[:12]]
    return hints, None if hints else SkipReason.NO_EDGE_CONDITIONS
