"""Prompt for a connected group of real Python units."""

PROMPT_VERSION = "integration-v1"

SYSTEM = (
    "Write one to three Python pytest tests for the supplied integration group. "
    "Return only the test code in a Python code block."
)

USER_TEMPLATE = (
    "Context:\n```json\n{context_json}\n```\n\nRules:\n{rules}\n"
    "Name tests {test_name}, replacing <n> with numbers starting at one. "
    "Call the real entry unit and exercise its interactions with the real local members. "
    "Assert observable effects across members wherever those effects are observable. "
    "Use only the supplied external mock targets to replace I/O. "
    "Do not replace, patch or spy on any local group member."
)
