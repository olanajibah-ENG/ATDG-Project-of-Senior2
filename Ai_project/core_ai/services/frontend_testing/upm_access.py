"""
F6 seam module for allowed shared imports from Feature 1.

This is the ONLY F6 file allowed to import from Feature 1, per F6 Charter Section 6.
It re-exports UpmJWTAuthentication, ensure_can_use_project, and get_mongo_db.
"""

# Import from Feature 1 (allowed shared reuse per F6 Charter Section 6)
from core_ai.services.test_generation.auth import UpmJWTAuthentication
from core_ai.services.test_generation.project_access import ensure_can_use_project
from core_ai.mongo_utils import get_mongo_db

__all__ = [
    "UpmJWTAuthentication",
    "ensure_can_use_project",
    "get_mongo_db",
]
