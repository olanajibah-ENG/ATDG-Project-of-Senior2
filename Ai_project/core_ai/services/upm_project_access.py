"""Shared UPM project access and role-based membership verification."""

import logging
from typing import Protocol
from uuid import UUID

from django.conf import settings

from core_ai import api_errors

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5


class UpmProjectAccess:
    def __init__(self, base_url=None, timeout=TIMEOUT_SECONDS):
        self.base_url = (base_url or getattr(settings, "UPM_INTERNAL_URL", "http://web:8000")).rstrip("/")
        self.timeout = timeout

    def status_of(self, project_id, token):
        """HTTP status UPM gives this token for this project, or None when UPM does not answer."""
        import requests

        url = f"{self.base_url}/api/upm/projects/{project_id}/"
        try:
            response = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("[TESTS] UPM did not answer the project check: %s", exc)
            return None
        return response.status_code


_access = None


def get_project_access():
    global _access
    if _access is None:
        _access = UpmProjectAccess()
    return _access


def set_project_access(access):
    """For tests: put a fake in place (None puts the real one back on next use)."""
    global _access
    _access = access


class MembershipUnavailable(Exception):
    """The verifier could not obtain a project membership decision."""


class ProjectMembershipVerifier(Protocol):
    def verify(self, user: object, project_id: str, token: str) -> bool:
        """Return the user's access decision, or raise MembershipUnavailable."""
        ...


class UpmProjectMembershipVerifier:
    def __init__(self, status_of):
        self._status_of = status_of

    def verify(self, user, project_id: str, token: str) -> bool:
        role = user.claims.get("role_type")
        if role == "REVIEWER":
            return True
        if role != "DEVELOPER":
            return False

        try:
            UUID(project_id)
        except ValueError:
            return False

        status = self._status_of(project_id, token)
        if status == 200:
            return True
        if status in (403, 404):
            return False
        if status == 401:
            raise api_errors.unauthorized("UPM refused the token.")
        raise MembershipUnavailable
