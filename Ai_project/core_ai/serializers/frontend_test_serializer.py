"""
F6 serializers for frontend test runs and artifacts.
"""

from rest_framework import serializers


class RunSerializer(serializers.Serializer):
    """Serializer for frontend test runs."""

    run_id = serializers.CharField(read_only=True)
    project_id = serializers.UUIDField()
    user_id = serializers.CharField(read_only=True)
    target_url = serializers.URLField()
    configuration = serializers.DictField(read_only=True, required=False)
    mode = serializers.CharField(read_only=True, required=False)
    steps = serializers.ListField(read_only=True, required=False)
    status = serializers.CharField(read_only=True)
    error = serializers.DictField(read_only=True, required=False, allow_null=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)
    # Spec 04: terminal run fields (absent until the executor writes them)
    started_at = serializers.DateTimeField(read_only=True, required=False, allow_null=True)
    finished_at = serializers.DateTimeField(read_only=True, required=False, allow_null=True)
    pages = serializers.ListField(read_only=True, required=False)
    exit_code = serializers.IntegerField(read_only=True, required=False, allow_null=True)
    blocked = serializers.BooleanField(read_only=True, required=False)
    # Spec 05: artifact metadata embedded on the run document
    artifacts = serializers.ListField(read_only=True, required=False)
    artifacts_expired = serializers.BooleanField(read_only=True, required=False)


class RunDetailSerializer(RunSerializer):
    """Expose the original scenario separately from execution results."""

    scenario_steps = serializers.ListField(source="scenario.steps", read_only=True)
    scenario_viewports = serializers.ListField(source="scenario.viewports", read_only=True)
    allow_submit = serializers.BooleanField(source="scenario.allow_submit", read_only=True)


class ArtifactSerializer(serializers.Serializer):
    """Serializer for artifact entries embedded on a run (Spec 05)."""

    id = serializers.CharField(read_only=True)
    type = serializers.CharField(read_only=True)
    viewport = serializers.CharField(read_only=True, required=False, allow_null=True)
    page_url = serializers.CharField(read_only=True, required=False, allow_null=True)
    content_type = serializers.CharField(read_only=True)
    size_bytes = serializers.IntegerField(read_only=True)


class CreateRunSerializer(serializers.Serializer):
    """Serializer for creating a frontend test run.

    Spec 07: accepts the flat Spec-Kit scenario shape alongside the legacy
    ``{target_url, configuration{}}`` smoke shape. Mode-field rules and
    ``ownership_confirmed`` are enforced in the view.
    """

    target_url = serializers.URLField()
    configuration = serializers.DictField(required=False, allow_null=True)
    # Spec 07 flat fields
    mode = serializers.ChoiceField(
        choices=["smoke", "scenario"], required=False)
    steps = serializers.ListField(
        child=serializers.DictField(), required=False)
    secrets = serializers.DictField(
        child=serializers.CharField(), required=False)
    allow_submit = serializers.BooleanField(required=False)
    viewports = serializers.ListField(
        child=serializers.CharField(), required=False)
    ownership_confirmed = serializers.BooleanField(required=False)
    crawl_depth = serializers.IntegerField(required=False)
    max_pages = serializers.IntegerField(required=False)
    timeouts = serializers.DictField(required=False)
    user_agent = serializers.CharField(required=False, allow_blank=False)


class AISuggestSerializer(serializers.Serializer):
    """Serializer for AI scenario suggestions (Spec 08).

    Advisory only — intentionally NOT run-shaped: no ``mode``, ``steps``,
    ``secrets`` values, ``viewports``, or ``configuration`` fields.
    """

    target_url = serializers.URLField()
    goal = serializers.CharField(max_length=2000, allow_blank=False)
    ownership_confirmed = serializers.BooleanField(required=True)
    secret_names = serializers.ListField(
        child=serializers.CharField(max_length=64), required=False)
    context = serializers.ChoiceField(
        choices=["none", "page"], required=False, default="none")
