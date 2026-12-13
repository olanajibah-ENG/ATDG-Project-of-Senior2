"""May this user start a test job on this project? UPM decides.

This service has no table of UPM projects or owners. UPM does: its route
`GET /api/upm/projects/<id>/` answers 200 only to the project's owner and 404 to anyone else.
So before a job is created we call that route with the caller's own token, from inside the
docker network (settings.UPM_INTERNAL_URL), and follow its answer:

    200        → allowed
    403 / 404  → 404 "Project not found" (we do not say whether it exists)
    401        → 401 (the token was refused by UPM)
    no answer  → 503: we refuse rather than allow

Nothing is stored here: UPM stays the only source of who owns what.
"""
import logging

from core_ai.services.test_generation import errors
from core_ai.services.upm_project_access import (
    TIMEOUT_SECONDS,
    UpmProjectAccess,
    get_project_access,
    set_project_access,
)

logger = logging.getLogger(__name__)


def ensure_can_use_project(project_id, token):
    status = get_project_access().status_of(project_id, token)
    if status == 200:
        return
    if status in (403, 404):
        raise errors.not_found("Project not found.")
    if status == 401:
        raise errors.unauthorized("UPM refused the token.")
    logger.warning("[TESTS] project check for %s got %s", project_id, status)
    raise errors.service_unavailable("Could not check the project with UPM. Try again shortly.")
