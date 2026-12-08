"""
F6 domain models and ID helpers (Feature 6 - Frontend UI Testing).

F6-owned file inside the unified core_ai/models/ layout. Feature 1 files
(testgen.py, __init__.py, etc.) are untouched; this module is imported
explicitly as core_ai.models.frontend_testing.

ID patterns per F6 Charter: `fr_` + 12 hex for runs, `fa_` + 10 hex for artifacts.
"""

import uuid


def new_run_id() -> str:
    """Generate a new run ID: `fr_` + 12 hexadecimal characters."""
    return "fr_" + uuid.uuid4().hex[:12]


def new_artifact_id() -> str:
    """Generate a new artifact ID: `fa_` + 10 hexadecimal characters."""
    return "fa_" + uuid.uuid4().hex[:10]
