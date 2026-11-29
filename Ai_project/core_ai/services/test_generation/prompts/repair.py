"""Repair request and answer contract (repair-v2).

Changing any text here means changing PROMPT_VERSION, so that answers stored under the old
instructions are not reused.

Two answer shapes only, each fully specified:
  fix_test      VERDICT + REASON + one fenced python block (the complete test file)
  suspect_code  exactly six lines (VERDICT, LOCATION, QUOTE, OBSERVED, EXPECTED, EXPLANATION), no code

An answer that mixes the shapes (a second VERDICT line, a code block inside a suspect_code answer,
text before the verdict, extra lines) is invalid. The caller counts it as an attempt.
`check_suspect` then tests a well-formed suspect_code claim against the docstring and the failure.
"""
import json
import re
from dataclasses import dataclass

from django.conf import settings

PROMPT_VERSION = "repair-v2"

SYSTEM = """A generated pytest test failed. Decide whether the test is wrong or the application code is wrong.

Before answering, recompute the expected value yourself: take the rule quoted from the unit's
docstring and apply it to the exact inputs the failing test uses. If your result equals what the
code actually returned, the test was wrong: answer fix_test. Answer suspect_code only when your
recomputed value differs from what the code returned AND a sentence in the docstring supports your
value. If the context has no docstring, answer fix_test.

Reply in exactly one of these two shapes and write nothing else.

Shape 1, the test is wrong:
VERDICT: fix_test
REASON: <one line, not empty>
```python
<the complete corrected pytest file>
```

Shape 2, the code contradicts its documentation:
VERDICT: suspect_code
LOCATION: <file and failing branch>
QUOTE: "<exact words copied from the docstring>"
OBSERVED: <what the code returned or raised, copied from the failure>
EXPECTED: <what the quoted rule requires for these inputs>
EXPLANATION: <one line>

Shape 2 is exactly these six lines: no code block, no second VERDICT line, nothing before or after.
In the test file import the application function. Never redefine it."""

_VERDICT_LINE = re.compile(r"^VERDICT:[ \t]*(\S+)[ \t]*$", re.M)
_FIX = re.compile(r"VERDICT:[ \t]*fix_test[ \t]*\nREASON:[ \t]*([^\n]+)\n\s*```python[ \t]*\n(.+?)\n```", re.S)
_SUSPECT_KEYS = ("VERDICT", "LOCATION", "QUOTE", "OBSERVED", "EXPECTED", "EXPLANATION")

# A suspect_code claim carrying one of these is rejected and counted as an attempt.
# `observed_not_in_failure` is only reported: short values such as "0" or "None" make that
# check weak, so look at its rate before making it a rejection.
HARD_PROBLEMS = ("no_docstring", "quote_not_in_docstring", "expected_equals_observed")


@dataclass
class RepairAnswer:
    verdict: str
    reason: str = ""
    code: str = ""
    location: str = ""
    quote: str = ""
    observed: str = ""
    expected: str = ""
    explanation: str = ""
    problem: str = ""


def build(context, failure, adapter, docstring=None):
    if docstring is None:
        docstring = ((context or {}).get("unit") or {}).get("docstring")
    limit = settings.TESTGEN_REPAIR_OUTPUT_CHARS
    rejection = failure.get("last_rejection")
    prefix = ""
    if rejection:
        prefix = (f"Your previous answer was rejected: {rejection.get('rule', '')}\n"
                  f"{rejection.get('detail', '')}\n{(rejection.get('code') or '')[:limit]}\n")
    payload = dict(context=context, docstring=docstring, cause=failure["reason_code"],
                   detail=failure.get("reason_detail"), failing_test=failure.get("test_code"),
                   failures=failure.get("tests", []), output=(failure.get("output") or "")[:limit],
                   rules=adapter.prompt_rules())
    return SYSTEM, prefix + json.dumps(payload, ensure_ascii=False, default=str)


def parse(text):
    text = (text or "").strip()
    if len(_VERDICT_LINE.findall(text)) != 1:
        return RepairAnswer("invalid", problem="verdict_line_count")
    verdict = _VERDICT_LINE.search(text).group(1)
    if verdict == "fix_test":
        match = _FIX.fullmatch(text)
        if match and match[1].strip() and match[2].strip() and "```" not in match[2]:
            return RepairAnswer("fix_test", reason=match[1].strip(), code=match[2])
        return RepairAnswer("invalid", problem="fix_test_shape")
    if verdict == "suspect_code":
        if "```" in text:
            return RepairAnswer("invalid", problem="code_in_suspect_answer")
        return _parse_suspect(text)
    return RepairAnswer("invalid", problem="unknown_verdict")


def _parse_suspect(text):
    lines = [line.strip() for line in text.split("\n")]
    if len(lines) != len(_SUSPECT_KEYS):
        return RepairAnswer("invalid", problem="suspect_shape")
    values = {}
    for key, line in zip(_SUSPECT_KEYS, lines):
        match = re.fullmatch(rf"{key}:[ \t]*(.+)", line)
        if not match or not match[1].strip():
            return RepairAnswer("invalid", problem="suspect_shape")
        values[key] = match[1].strip()
    if values["VERDICT"] != "suspect_code":
        return RepairAnswer("invalid", problem="suspect_shape")
    return RepairAnswer("suspect_code", location=values["LOCATION"], quote=values["QUOTE"].strip('"“” '),
                        observed=values["OBSERVED"], expected=values["EXPECTED"],
                        explanation=values["EXPLANATION"])


def check_suspect(answer, docstring, failure_text):
    """Problems found in a well-formed suspect_code answer (empty list: it holds together)."""
    problems = []
    doc, quote = normalize_contract_text(docstring), normalize_contract_text(answer.quote)
    if not doc:
        problems.append("no_docstring")
    elif len(quote) < 8 or quote not in doc:
        problems.append("quote_not_in_docstring")
    observed = normalize_contract_text(answer.observed)
    if observed not in normalize_contract_text(failure_text):
        problems.append("observed_not_in_failure")
    if observed == normalize_contract_text(answer.expected):
        problems.append("expected_equals_observed")
    return problems


def normalize_contract_text(text):
    text = str(text or "").replace("“", '"').replace("”", '"')
    return " ".join(text.split()).strip(" \"'").casefold()
