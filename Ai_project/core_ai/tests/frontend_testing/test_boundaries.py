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
    # F6-owned modules in the unified core_ai/models + core_ai/repository layout
    "core_ai.models.frontend_testing",
    "core_ai.repository.frontend_run_repo",
    "core_ai.repository.frontend_artifact_repo",
    "core_ai.repository.frontend_audit_repo",
    "core_ai.repository.frontend_secret_repo",
    F6_PACKAGE,
)

# F6-owned modules living in the unified core_ai/models + core_ai/repository
# layout. Imports of these are permitted for F6 code; all other core_ai.models,
# core_ai.repository, and core_ai.services.test_generation imports are forbidden.
F6_UNIFIED_MODULES = (
    "core_ai.models.frontend_testing",
    "core_ai.repository.frontend_run_repo",
    "core_ai.repository.frontend_artifact_repo",
    "core_ai.repository.frontend_audit_repo",
    "core_ai.repository.frontend_secret_repo",
)


def _is_f6_unified(name):
    return any(name == m or name.startswith(m + ".") for m in F6_UNIFIED_MODULES)


def _is_forbidden_f1_import(name):
    """True for Feature 1 / foreign core_ai imports; F6 unified modules exempt."""
    if _is_f6_unified(name):
        return False
    return (
        name.startswith("core_ai.services.test_generation")
        or name == "core_ai.models" or name.startswith("core_ai.models.")
        or name == "core_ai.repository" or name.startswith("core_ai.repository.")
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
        # Skip seam modules (upm_access.py → Feature 1 auth/project;
        # llm_access.py → core_ai.ai_engine, Spec 08) which have their own
        # dedicated allowlist tests below.
        if os.path.basename(path) in ("upm_access.py", "llm_access.py"):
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

# ── F6 Spec 04: boundary assertions (T028) ──────────────────────────────────
# docker_runner.py is the ONLY F6 module allowed to import the docker package.

F6_SPEC04_FILES = [
    os.path.join(F6_PACKAGE_DIR, name)
    for name in (
        "docker_runner.py",
        "statuses.py",
        "models.py",
        "errors.py",
        "rate_limiter.py",
        "retention.py",
        "url_validator.py",
        "scenario_validator.py",
        "secrets.py",
        "llm_access.py",
        "ai_assist.py",
        "page_context.py",
        "__init__.py",
    )
] + [
    os.path.join(CORE_AI_DIR, "models", "frontend_testing.py"),
    os.path.join(CORE_AI_DIR, "repository", "frontend_run_repo.py"),
    os.path.join(CORE_AI_DIR, "repository", "frontend_artifact_repo.py"),
    os.path.join(CORE_AI_DIR, "repository", "frontend_audit_repo.py"),
    os.path.join(CORE_AI_DIR, "repository", "frontend_secret_repo.py"),
    os.path.join(CORE_AI_DIR, "celery_tasks", "frontend_tasks.py"),
    os.path.join(CORE_AI_DIR, "views", "frontend_test_views.py"),
    os.path.join(CORE_AI_DIR, "serializers", "frontend_test_serializer.py"),
]


def test_only_docker_runner_imports_docker():
    """Only services/frontend_testing/docker_runner.py may import docker (FR-001, FR-005)."""
    offenders = []
    for path in F6_SPEC04_FILES:
        if not os.path.exists(path):
            continue
        rel = _rel(path)
        if rel.endswith("services/frontend_testing/docker_runner.py"):
            continue  # the one allowed importer
        for name in _imports(path):
            if name == "docker" or name.startswith("docker."):
                offenders.append((rel, name))
    assert offenders == [], f"Non-runner F6 files import docker: {offenders}"


def test_docker_runner_has_no_feature1_imports():
    """docker_runner.py must not import Feature 1 modules (FR-005)."""
    path = os.path.join(F6_PACKAGE_DIR, "docker_runner.py")
    if not os.path.exists(path):
        pytest.skip("docker_runner.py not found")
    offenders = []
    for name in _imports(path):
        if _is_forbidden_f1_import(name):
            offenders.append(name)
    assert offenders == [], f"docker_runner.py imports Feature 1 modules: {offenders}"

# ── F6 Spec 04: end boundary assertions ─────────────────────────────────────

# ── F6 Spec 05: boundary assertions (T025) ──────────────────────────────────
# artifacts.py must use the dedicated frontend_artifacts GridFS bucket only —
# never the default fs bucket or Feature-1 mongo_utils GridFS helpers.

ARTIFACT_REPO_PATH = os.path.join(CORE_AI_DIR, "repository", "frontend_artifact_repo.py")


def test_artifacts_uses_dedicated_bucket_only():
    """frontend_artifact_repo.py must use the dedicated frontend_artifacts bucket only."""
    if not os.path.exists(ARTIFACT_REPO_PATH):
        pytest.skip("frontend_artifact_repo.py not found")
    with open(ARTIFACT_REPO_PATH, encoding="utf-8") as handle:
        src = handle.read()
    assert "F6_ARTIFACTS_COLLECTION" in src
    for forbidden in ("save_to_gridfs(", "read_from_gridfs(",
                      "delete_from_gridfs(", "get_gridfs("):
        assert forbidden not in src, f"frontend_artifact_repo.py calls {forbidden}"
    # GridFS must be constructed with the F6 collection name, not default fs.
    assert 'collection=settings.F6_ARTIFACTS_COLLECTION' in src or \
        "collection=settings.F6_ARTIFACTS_COLLECTION" in src.replace(" ", "")


def test_artifacts_no_feature1_imports():
    """frontend_artifact_repo.py must not import Feature 1 modules (FR-040).

    F6-owned unified modules (core_ai.models.frontend_testing,
    core_ai.repository.frontend_run_repo, core_ai.repository.frontend_artifact_repo)
    are explicitly permitted.
    """
    if not os.path.exists(ARTIFACT_REPO_PATH):
        pytest.skip("frontend_artifact_repo.py not found")
    offenders = []
    for name in _imports(ARTIFACT_REPO_PATH):
        if _is_forbidden_f1_import(name):
            offenders.append(name)
    assert offenders == [], f"frontend_artifact_repo.py imports Feature 1 modules: {offenders}"


def test_artifacts_does_not_import_docker():
    """docker_runner.py remains the only docker importer (Spec 04 FR-001)."""
    for path in (ARTIFACT_REPO_PATH,
                 os.path.join(F6_PACKAGE_DIR, "artifacts.py")):
        if not os.path.exists(path):
            continue
        for name in _imports(path):
            assert name != "docker" and not name.startswith("docker."), \
                f"{_rel(path)} imports docker: {name}"

# ── F6 Spec 05: end boundary assertions ─────────────────────────────────────

# ── F6 Spec 08: boundary assertions ─────────────────────────────────────────
# llm_access.py is the ONLY F6 module allowed to import core_ai.ai_engine.
# ai_assist.py / page_context.py / views must never import it directly.

_SPEC08_DIR = F6_PACKAGE_DIR


def _f6_package_py_files():
    return [p for p in _python_files(_SPEC08_DIR)
            if os.path.basename(p) != "upm_access.py"]


def test_llm_access_is_sole_ai_engine_importer():
    """Only services/frontend_testing/llm_access.py may import ai_engine (Spec 08)."""
    offenders = []
    for path in _f6_package_py_files():
        rel = _rel(path)
        is_seam = rel.endswith("services/frontend_testing/llm_access.py")
        for name in _imports(path):
            if name.startswith("core_ai.ai_engine") and not is_seam:
                offenders.append((rel, name))
    assert offenders == [], f"Non-seam F6 files import ai_engine: {offenders}"


def test_llm_seam_imports_only_ai_engine():
    """llm_access.py may import ai_engine.{gateway,estimation,errors} + stdlib/django only."""
    path = os.path.join(F6_PACKAGE_DIR, "llm_access.py")
    if not os.path.exists(path):
        pytest.skip("llm_access.py not found")
    offenders = []
    for name in _imports(path):
        if name.startswith("core_ai") and not name.startswith("core_ai.ai_engine"):
            offenders.append(name)
    assert offenders == [], f"llm_access.py imports non-ai_engine core_ai: {offenders}"


def test_no_evaluate_or_observe_in_assist_modules():
    """Spec 08 modules must not contain evaluate/observe markers (charter errata)."""
    banned = ("evaluate(", "evaluate_handle", "observe", "run_observe")
    for name in ("ai_assist.py", "page_context.py", "llm_access.py"):
        path = os.path.join(F6_PACKAGE_DIR, name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as handle:
            src = handle.read()
        for marker in banned:
            assert marker not in src, f"{name} contains banned marker {marker!r}"

# ── F6 Spec 08: end boundary assertions ─────────────────────────────────────
