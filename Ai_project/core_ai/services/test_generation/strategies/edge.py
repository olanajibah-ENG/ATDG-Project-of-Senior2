from ..context import build_unit_context
from ..prompts import edge as edge_prompt
from ..statuses import Level
from .base import TestKindStrategy


class EdgeStrategy(TestKindStrategy):
    level = Level.EDGE
    prompt_version = edge_prompt.PROMPT_VERSION

    def build_context(self, unit, analyses_by_path, adapter):
        context = build_unit_context(unit, analyses_by_path, adapter, level=self.level)
        if context is not None:
            context["edge_hints"] = unit.get("edge_hints", [])
        return context

    def prompt_sections(self):
        return edge_prompt.SYSTEM, edge_prompt.USER_TEMPLATE
