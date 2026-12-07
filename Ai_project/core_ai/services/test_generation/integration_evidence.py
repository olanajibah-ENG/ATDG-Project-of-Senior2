"""Verify an isolated integration run's call-phase report against source and test code."""

import ast
import json

from .acceptance import test_sha256
from .languages.python_adapter import split_unit_id
from .results import MAX_RESULT_BYTES


_DEFINITIONS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _body_lines(tree, owner, name):
    scope = tree
    for part in [*(owner.split(".") if owner else ()), name]:
        scope = next((node for node in scope.body
                      if isinstance(node, _DEFINITIONS) and node.name == part), None)
        if scope is None:
            return set()
    lines = set()
    pending = list(scope.body)
    while pending:
        node = pending.pop()
        if isinstance(node, _DEFINITIONS):
            continue
        if isinstance(node, (ast.stmt, ast.expr)) and hasattr(node, "lineno"):
            lines.add(node.lineno)
        pending.extend(ast.iter_child_nodes(node))
    lines.discard(scope.lineno)
    return lines


def verify_call_evidence(raw, *, reader, job, record, run_id):
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_RESULT_BYTES:
        return None, []
    try:
        report = json.loads(raw)
    except (ValueError, RecursionError):
        return None, []
    identity = {
        "schema_version": 1, "run_id": run_id, "version_number": job["version_number"],
        "test_sha256": test_sha256(record.get("test_code")),
    }
    if not isinstance(report, dict) or any(report.get(key) != value for key, value in identity.items()):
        return None, []
    files = report.get("files")
    if not isinstance(files, dict) or any(
        not isinstance(lines, list) or any(type(line) is not int or line < 1 for line in lines)
        for lines in files.values()
    ):
        return None, []

    file_ids = {file["path"]: file["file_id"] for file in job["files"]}
    trees = {}
    covered = []
    for member in sorted(set(record["member_unit_ids"])):
        path, owner, name = split_unit_id(member)
        if not files.get(path) or path not in file_ids:
            continue
        if path not in trees:
            try:
                trees[path] = ast.parse(reader.content_of(file_ids[path]) or "")
            except (SyntaxError, ValueError, RecursionError):
                trees[path] = ast.Module(body=[], type_ignores=[])
        if _body_lines(trees[path], owner, name).intersection(files[path]):
            covered.append(member)
    return {**identity, "files": files}, covered
