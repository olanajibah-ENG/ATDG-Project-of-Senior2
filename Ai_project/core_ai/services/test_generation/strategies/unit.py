from django.conf import settings

from core_ai.services.test_generation import context as context_module
from core_ai.services.test_generation.prompts import unit as unit_prompt
from core_ai.services.test_generation.statuses import Level
from core_ai.services.test_generation.strategies.base import TestKindStrategy


class UnitStrategy(TestKindStrategy):
    """One function or method: its code, its class, and the signatures of what it calls."""

    level = Level.UNIT
    prompt_version = unit_prompt.PROMPT_VERSION

    def __init__(self):
        self.prompt_version = settings.TESTGEN_UNIT_PROMPT
        if self.prompt_version not in unit_prompt.PROMPTS:
            raise ValueError(f"Unknown unit prompt: {self.prompt_version}")
        self.context_mode = settings.TESTGEN_CONTEXT_MODE
        if self.context_mode not in ("graph", "plain"):
            raise ValueError(f"Unknown unit context mode: {self.context_mode}")

    def build_context(self, unit, analyses_by_path, adapter):
        if self.context_mode == "plain":
            unit = {**unit, "callees": [], "externals": []}
        return context_module.build_unit_context(unit, analyses_by_path, adapter, level=self.level)

    def request_hash(self, context):
        if self.context_mode == "plain":
            return context_module.context_hash({**context, "context_mode": "plain"}, self.prompt_version)
        return super().request_hash(context)

    def prompt_sections(self):
        return unit_prompt.PROMPTS[self.prompt_version]
