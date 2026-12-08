"""F6 runner isolation boundary tests."""

import ast
import os
from pathlib import Path


candidates = [
    Path(os.getcwd()) / "frontend_runner",
    Path("/app/frontend_runner"),
]
if os.environ.get("PYTHONPATH"):
    candidates.append(Path(os.environ["PYTHONPATH"]) / "frontend_runner")
candidates.extend([Path("/tmp/frontend_runner"), Path(__file__).resolve().parents[4] / "frontend_runner"])
RUNNER = next((path for path in candidates if path.exists()), candidates[-1])

FORBIDDEN = (
    "docker", "celery", "redis", "pymongo", "core_ai.mongo_utils",
    "core_ai.services.test_generation", "UPM_Project",
)


def test_runner_imports_no_backend_or_feature1_modules():
    offenders = []
    for path in RUNNER.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            name = None
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            else:
                names = []
            for imported in names:
                if imported.startswith(FORBIDDEN):
                    offenders.append((str(path), imported))
    assert offenders == []


def test_runner_has_no_start_cmd_or_backend_fields():
    # Spec 07: "scenario"/"secrets" are now legitimate runner mode names;
    # only backend-dispatch fields remain forbidden.
    forbidden_text = ("start_cmd",)
    for path in RUNNER.rglob("*"):
        if path.is_file() and path.suffix in (".py", ".md", ""):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for marker in forbidden_text:
                if marker in text:
                    raise AssertionError(f"Forbidden Spec 02 marker {marker!r} in {path}")
