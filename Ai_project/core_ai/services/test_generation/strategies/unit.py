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

    def build_context(self, unit, analyses_by_path, adapter):
        return context_module.build_unit_context(unit, analyses_by_path, adapter, level=self.level)

    def prompt_sections(self):
        return unit_prompt.PROMPTS[self.prompt_version]
