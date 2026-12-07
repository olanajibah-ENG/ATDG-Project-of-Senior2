from ..integration_planning import build_group_context
from ..prompts import integration as integration_prompt
from ..statuses import Level
from .base import TestKindStrategy


class IntegrationStrategy(TestKindStrategy):
    level = Level.INTEGRATION
    prompt_version = integration_prompt.PROMPT_VERSION

    def build_context(self, unit, analyses_by_path, adapter):
        return build_group_context(unit, analyses_by_path, adapter)

    def prompt_sections(self):
        return integration_prompt.SYSTEM, integration_prompt.USER_TEMPLATE
