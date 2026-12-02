"""Prompts for boundary and exception coverage."""

PROMPT_VERSION = "edge-v2"

SYSTEM = (
    "Write a Python pytest file for the boundary behavior of the given unit. "
    "Return only the test code in a Python code block."
)

USER_TEMPLATE = (
    "Context:\n```json\n{context_json}\n```\n\nRules:\n{rules}\n"
    "Name tests {test_name}, replacing <n> with a sequential number. "
    "For comparisons, exercise the threshold and values on either side when meaningful. "
    "For membership and other branches, exercise both outcomes. Cover explicit exceptions. "
    "Consider None, empty, zero, and negative values when relevant to the contract. "
    "First derive expected outcomes from the unit docstring, including explicit prose limits "
    "and documented return values. Treat a documented maximum as inclusive: assert that "
    "reaching it succeeds and that the next distinct addition is refused when the contract "
    "says so. Use comparisons in the body to choose inputs at and around the boundary. "
    "When code and documentation conflict, assert the documented result at the conflicting "
    "input so the test exposes the discrepancy. Check documented exception types. "
    "Use realistic setup and call the real unit."
)
