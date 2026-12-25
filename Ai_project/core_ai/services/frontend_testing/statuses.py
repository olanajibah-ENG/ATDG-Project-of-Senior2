"""
F6 run status constants.

Follows Feature 1's pattern: plain string constants within a class.
"""


class RunStatus:
    """Status values for frontend test runs."""

    # Spec 01: runs stay in queued state
    QUEUED = "queued"

    # Future specs: execution states
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ISSUES = "completed_with_issues"
    FAILED = "failed"
    ENVIRONMENT_ERROR = "environment_error"
    CANCELLED = "cancelled"
