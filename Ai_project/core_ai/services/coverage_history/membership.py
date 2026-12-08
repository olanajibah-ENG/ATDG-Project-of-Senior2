"""Project membership contract shared by coverage history endpoints."""

from typing import Protocol
from uuid import UUID

from core_ai.services.test_generation import errors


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
            raise errors.unauthorized("UPM refused the token.")
        raise MembershipUnavailable
