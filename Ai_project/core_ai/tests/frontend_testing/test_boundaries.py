"""
F6 boundary tests.

Verifies that F6 package imports only allowed modules and that only entry files import F6 package.
Mirrors Feature 1's boundary test pattern.
"""

import ast
import os
import pytest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_AI_DIR = os.path.dirname(os.path.dirname(TESTS_DIR))
PROJECT_DIR = os.path.dirname(CORE_AI_DIR)
F6_PACKAGE_DIR = os.path.join(CORE_AI_DIR, "services", "frontend_testing")
F6_PACKAGE = "core_ai.services.frontend_testing"

# F6 is allowed to import from these shared modules (per F6 Charter Section 6)
F6_SHARED_ALLOWED = (
    "core_ai.mongo_utils",
    "core_ai.services.test_generation.auth",  # UpmJWTAuthentication
    "core_ai.services.test_generation.project_access",  # ensure_can_use_project
    F6_PACKAGE,
)

# Files allowed to import F6 package
F6_ENTRY_FILES = {
    "core_ai/views/frontend_test_views.py",
    "core_ai/serializers/frontend_test_serializer.py",
    "core_ai/celery_tasks/frontend_tasks.py",
}


def _python_files(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(folder, name)


def _rel(path):
    return os.path.relpath(path, PROJECT_DIR).replace("\\", "/")


def _imports(path):
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def test_f6_imports_only_allowed_modules():
    """F6 package must only import from allowed shared modules."""
    offenders = []
    for path in _python_files(F6_PACKAGE_DIR):
        # Skip the seam module (upm_access.py) which is allowed to import from Feature 1
        if os.path.basename(path) == "upm_access.py":
            continue
        for name in _imports(path):
            if name.startswith("core_ai") and not name.startswith(F6_SHARED_ALLOWED):
                offenders.append((_rel(path), name))
    assert offenders == [], f"F6 imported disallowed modules: {offenders}"


def test_f6_seam_module_imports_only_allowed():
    """F6 seam module (upm_access.py) must only import allowed Feature 1 modules."""
    seam_path = os.path.join(F6_PACKAGE_DIR, "upm_access.py")
    if not os.path.exists(seam_path):
        pytest.skip("upm_access.py not found")

    allowed_for_seam = (
        "core_ai.services.test_generation.auth",
        "core_ai.services.test_generation.project_access",
        "core_ai.mongo_utils",
    )

    offenders = []
    for name in _imports(seam_path):
        if name.startswith("core_ai") and not name.startswith(allowed_for_seam):
            offenders.append(name)
    assert offenders == [], f"Seam module imported disallowed modules: {offenders}"


def test_only_f6_entry_files_import_f6_package():
    """Only F6 entry files may import the F6 package."""
    offenders = []
    for path in _python_files(CORE_AI_DIR):
        rel = _rel(path)
        if rel.startswith(("core_ai/services/frontend_testing/", "core_ai/tests/")):
            continue  # F6 internals and tests may import anything
        if rel in F6_ENTRY_FILES:
            continue  # Entry files are allowed
        if any(name == F6_PACKAGE or name.startswith(F6_PACKAGE + ".") for name in _imports(path)):
            offenders.append(rel)
    assert offenders == [], f"Non-entry files imported F6 package: {offenders}"


# ── F6 Spec 03: boundary assertions (T033) ───────────────────────────────────

RUNNER_PATH = os.path.join(os.path.dirname(PROJECT_DIR), "Ai_project", "frontend_runner", "runner.py")
# Also try the Ai_project-relative path used in Spec 02
_runner_candidate = os.path.join(PROJECT_DIR, "frontend_runner", "runner.py")
if os.path.exists(_runner_candidate):
    RUNNER_PATH = _runner_candidate
PROXY_PATH = os.path.join(PROJECT_DIR, "f6_egress_proxy", "proxy.py")


def test_runner_spec03_adds_no_feature1_imports():
    """runner.py must not import docker, celery, pymongo, redis, or Feature 1 modules
    after Spec 03 proxy changes (T033)."""
    if not os.path.exists(RUNNER_PATH):
        pytest.skip("runner.py not found at expected path")
    forbidden = {"docker", "celery", "pymongo", "redis"}
    offenders = []
    for name in _imports(RUNNER_PATH):
        root = name.split(".")[0]
        if root in forbidden:
            offenders.append(name)
        if name.startswith("core_ai.services.test_generation"):
            offenders.append(name)
    assert offenders == [], f"runner.py has disallowed imports after Spec 03: {offenders}"


def test_proxy_uses_stdlib_only():
    """f6_egress_proxy/proxy.py must import only standard library modules (T046)."""
    if not os.path.exists(PROXY_PATH):
        pytest.skip("proxy.py not found at expected path")
    # Known stdlib modules used by proxy.py
    stdlib_allowed = {
        "asyncio", "ipaddress", "json", "logging", "os", "re", "socket",
        "sys", "typing", "config",  # config is the sibling module
    }
    offenders = []
    for name in _imports(PROXY_PATH):
        root = name.split(".")[0]
        if root not in stdlib_allowed:
            offenders.append(name)
    assert offenders == [], f"proxy.py imports non-stdlib modules: {offenders}"

# ── F6 Spec 03: end boundary assertions ──────────────────────────────────────
