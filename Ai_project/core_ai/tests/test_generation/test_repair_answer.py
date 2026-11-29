import json

import pytest
from django.test import override_settings

from core_ai.services.test_generation.prompts import repair

FIX = """VERDICT: fix_test
REASON: stock must cover the request
```python
from inventory import reserve


def test_reserve__unit_1():
    assert reserve({"A": 2}, {"A": 2}, False)[0] == {"A": 0}
```"""

SUSPECT = """VERDICT: suspect_code
LOCATION: counting.py count_items, empty-list branch
QUOTE: "An empty list has zero items."
OBSERVED: None
EXPECTED: 0
EXPLANATION: the code returns None where the docstring says zero."""

DOCSTRING = """Return the number of items.

    An empty list has zero items.
    """


def _suspect(**changes):
    values = dict(
        LOCATION="counting.py count_items",
        QUOTE='"An empty list has zero items."',
        OBSERVED="None",
        EXPECTED="0",
        EXPLANATION="one line",
    )
    values.update(changes)
    return "VERDICT: suspect_code\n" + "\n".join(f"{k}: {v}" for k, v in values.items())


class _Adapter:
    def prompt_rules(self):
        return "rules"


# ---- parse: fix_test ----------------------------------------------------------------------

def test_fix_test_is_parsed_with_complete_code():
    answer = repair.parse(FIX)
    assert answer.verdict == "fix_test"
    assert answer.reason == "stock must cover the request"
    assert "def test_reserve__unit_1" in answer.code and "```" not in answer.code


@pytest.mark.parametrize("text", [
    "VERDICT: fix_test\nREASON:\n```python\npass\n```",                   # empty reason
    "VERDICT: fix_test\nREASON: ok",                                       # no code block
    "VERDICT: fix_test\nREASON: ok\n```python\n   \n```",                  # empty code
    "Here is my answer.\n" + FIX,                                          # text before
    FIX + "\nHope this helps.",                                            # text after
    FIX + "\n```python\nprint(1)\n```",                                    # second code block
])
def test_fix_test_with_wrong_shape_is_invalid(text):
    answer = repair.parse(text)
    assert answer.verdict == "invalid"
    assert answer.problem == "fix_test_shape"


# ---- parse: suspect_code ------------------------------------------------------------------

def test_suspect_code_is_parsed_with_all_fields():
    answer = repair.parse(SUSPECT)
    assert answer.verdict == "suspect_code"
    assert answer.location == "counting.py count_items, empty-list branch"
    assert answer.quote == "An empty list has zero items."
    assert (answer.observed, answer.expected) == ("None", "0")
    assert answer.code == ""


def test_order_state_regression_second_verdict_after_suspect_is_invalid():
    # The model reported suspect_code and then pasted a fix_test answer inside the explanation.
    text = SUSPECT + "\nVERDICT: fix_test\nREASON: the test is wrong\n```python\npass\n```"
    answer = repair.parse(text)
    assert answer.verdict == "invalid"
    assert answer.problem == "verdict_line_count"


def test_code_block_inside_suspect_answer_is_invalid():
    answer = repair.parse(SUSPECT + "\n```python\ndef test_x():\n    pass\n```")
    assert (answer.verdict, answer.problem) == ("invalid", "code_in_suspect_answer")


def test_multiline_explanation_is_invalid():
    answer = repair.parse(SUSPECT + "\nand a second line of explanation")
    assert (answer.verdict, answer.problem) == ("invalid", "suspect_shape")


@pytest.mark.parametrize("missing", ["QUOTE", "OBSERVED", "EXPECTED", "LOCATION", "EXPLANATION"])
def test_suspect_answer_missing_a_line_is_invalid(missing):
    text = "\n".join(line for line in SUSPECT.split("\n") if not line.startswith(missing + ":"))
    assert repair.parse(text).problem == "suspect_shape"


def test_suspect_answer_with_empty_value_is_invalid():
    assert repair.parse(_suspect(OBSERVED=" ")).problem == "suspect_shape"


def test_suspect_lines_in_the_wrong_order_are_invalid():
    lines = SUSPECT.split("\n")
    lines[2], lines[3] = lines[3], lines[2]
    assert repair.parse("\n".join(lines)).problem == "suspect_shape"


@pytest.mark.parametrize("text, problem", [
    ("", "verdict_line_count"),
    (None, "verdict_line_count"),
    ("no verdict here", "verdict_line_count"),
    ("VERDICT: maybe\nREASON: x", "unknown_verdict"),
])
def test_other_invalid_answers(text, problem):
    answer = repair.parse(text)
    assert (answer.verdict, answer.problem) == ("invalid", problem)


# ---- check_suspect ------------------------------------------------------------------------

FAILURE = "E   assert None == 0\nE    +  where None = count_items([])"


def test_a_genuine_suspect_claim_passes_every_check():
    assert repair.check_suspect(repair.parse(SUSPECT), DOCSTRING, FAILURE) == []


def test_planted_capacity_bug_claim_passes():
    answer = repair.parse(_suspect(
        QUOTE='"Enroll in at most five distinct courses."', OBSERVED="True", EXPECTED="False"))
    doc = "Enroll in at most five distinct courses.\n\nReturn True on enrollment and False otherwise."
    assert repair.check_suspect(answer, doc, "assert True == False") == []


def test_quote_is_matched_ignoring_case_and_whitespace():
    answer = repair.parse(_suspect(QUOTE='"an   EMPTY list\nhas zero items."'.replace("\n", " ")))
    assert repair.check_suspect(answer, DOCSTRING, FAILURE) == []


def test_quote_that_is_not_in_the_docstring_is_a_hard_problem():
    answer = repair.parse(_suspect(QUOTE='"Empty lists return zero."'))
    problems = repair.check_suspect(answer, DOCSTRING, FAILURE)
    assert "quote_not_in_docstring" in problems
    assert set(problems) & set(repair.HARD_PROBLEMS)


def test_too_short_quote_is_rejected():
    answer = repair.parse(_suspect(QUOTE='"zero"'))
    assert "quote_not_in_docstring" in repair.check_suspect(answer, DOCSTRING, FAILURE)


def test_no_docstring_means_suspect_code_cannot_stand():
    assert "no_docstring" in repair.check_suspect(repair.parse(SUSPECT), "", FAILURE)
    assert "no_docstring" in repair.check_suspect(repair.parse(SUSPECT), None, FAILURE)


def test_reserve_regression_recomputed_value_equals_observed_is_hard_problem():
    # The model computed the right value (what the code returned) and still blamed the code.
    answer = repair.parse(_suspect(OBSERVED="{'Y': 0}", EXPECTED="{'Y': 0}",
                                   QUOTE='"An empty list has zero items."'))
    problems = repair.check_suspect(answer, DOCSTRING, "assert {'Y': 0} == {'Y': 1}")
    assert "expected_equals_observed" in problems
    assert set(problems) & set(repair.HARD_PROBLEMS)


def test_observed_value_missing_from_the_failure_is_reported_but_not_hard():
    problems = repair.check_suspect(repair.parse(SUSPECT), DOCSTRING, "assert 7 == 0")
    assert problems == ["observed_not_in_failure"]
    assert not set(problems) & set(repair.HARD_PROBLEMS)


# ---- build --------------------------------------------------------------------------------

def _failure(**extra):
    return dict(reason_code="assertion", reason_detail="assert None == 0", test_code="def test(): ...",
                tests=[], output="o" * 50, **extra)


def test_build_adds_rejection_prefix_truncates_and_sends_the_docstring():
    failure = _failure(last_rejection={"rule": "guard:mocks_unit", "detail": "patches f", "code": "c" * 50})
    with override_settings(TESTGEN_REPAIR_OUTPUT_CHARS=10):
        system, user = repair.build({"unit": 1}, failure, _Adapter(), docstring="Doc.")
    assert system == repair.SYSTEM
    assert user.startswith("Your previous answer was rejected: guard:mocks_unit\npatches f\n")
    assert "c" * 10 in user and "c" * 11 not in user
    payload = json.loads(user[user.index("{"):])
    assert payload["output"] == "o" * 10 and payload["docstring"] == "Doc."


def test_build_accepts_a_rejection_without_candidate_code():
    failure = _failure(last_rejection={"rule": "invalid_answer", "detail": "verdict_line_count"})
    with override_settings(TESTGEN_REPAIR_OUTPUT_CHARS=100):
        _, user = repair.build({}, failure, _Adapter())
    assert user.startswith("Your previous answer was rejected: invalid_answer\nverdict_line_count\n")


def test_prompt_version_changed_with_the_contract():
    assert repair.PROMPT_VERSION == "repair-v2"
