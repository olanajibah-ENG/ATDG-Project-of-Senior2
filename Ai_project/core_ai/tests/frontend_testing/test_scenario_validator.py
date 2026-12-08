"""Unit tests for F6 Spec 07 scenario_validator (pure functions)."""

from core_ai.services.frontend_testing.scenario_validator import (
    validate_mode_fields,
    validate_secrets,
    validate_steps,
)


def _steps(*actions):
    return [{"action": a} for a in actions]


# ── validate_steps: happy paths ─────────────────────────────────────────────


def test_valid_minimal_scenario():
    steps, err = validate_steps([
        {"action": "goto", "url": "/login"},
        {"action": "fill", "target": {"label": "Username"}, "value": "alice"},
        {"action": "click", "target": {"role": "button", "name": "Sign in"}},
    ], secret_names=set())
    assert err is None
    assert len(steps) == 3
    assert steps[0] == {"action": "goto", "url": "/login"}
    assert steps[2]["target"] == {"role": "button", "name": "Sign in"}


def test_all_actions_accepted():
    steps, err = validate_steps([
        {"action": "goto", "url": "https://example.com/x"},
        {"action": "click", "target": {"css": "#go"}},
        {"action": "fill", "target": {"test_id": "user"}, "value": "v"},
        {"action": "select", "target": {"label": "Plan"}, "option": "pro"},
        {"action": "check", "target": {"text": "Agree"}, "checked": False},
        {"action": "press", "key": "Enter"},
        {"action": "press", "target": {"css": "input"}, "key": "Tab"},
        {"action": "wait_for", "target": {"css": ".x"},
         "state": "hidden", "timeout_ms": 500},
        {"action": "expect_visible", "target": {"role": "heading"}},
        {"action": "expect_text", "text": "Welcome", "contains": True},
        {"action": "expect_url", "contains": "/dashboard"},
        {"action": "expect_url", "equals": "https://example.com/done"},
        {"action": "screenshot", "name": "final-shot"},
    ], secret_names=set())
    assert err is None
    assert len(steps) == 13


def test_secret_ref_allowed_when_defined():
    steps, err = validate_steps([
        {"action": "fill", "target": {"label": "Password"},
         "value": "${secret:MY_PW}"},
        {"action": "select", "target": {"label": "Token"},
         "option": "${secret:API_TOKEN}"},
    ], secret_names={"MY_PW", "API_TOKEN"})
    assert err is None
    assert steps[0]["value"] == "${secret:MY_PW}"
    assert steps[1]["option"] == "${secret:API_TOKEN}"


# ── validate_steps: rejections ──────────────────────────────────────────────


def test_rejects_non_list_and_empty():
    for bad in (None, {}, "x", []):
        steps, err = validate_steps(bad, secret_names=set())
        assert steps is None and err is not None


def test_rejects_over_max_steps():
    steps, err = validate_steps(_steps("goto") * 31, secret_names=set(),
                                max_steps=30)
    assert steps is None
    assert "steps" in err["field"]


def test_rejects_unknown_action_and_evaluate():
    for action in ("evaluate", "script", "hover", "drag"):
        steps, err = validate_steps([{"action": action}], secret_names=set())
        assert steps is None
        assert err["field"].endswith(".action")


def test_rejects_unknown_step_fields():
    steps, err = validate_steps(
        [{"action": "click", "target": {"css": "#a"}, "js": "alert(1)"}],
        secret_names=set())
    assert steps is None
    assert "steps[0]" in err["field"]


def test_rejects_secret_ref_outside_fill_select():
    # ${secret:NAME} is only resolvable in fill.value / select.option;
    # anywhere else it is rejected rather than silently literal.
    for step in (
        {"action": "goto", "url": "${secret:X}"},
        {"action": "expect_text", "text": "${secret:X}"},
        {"action": "press", "key": "${secret:X}"},
        {"action": "fill", "target": {"label": "P"}, "value": "pre-${secret:X}"},
    ):
        steps, err = validate_steps([step], secret_names={"X"})
        assert steps is None, step
        assert "secret" in err["message"].lower(), (step, err)


def test_rejects_undefined_secret_ref():
    steps, err = validate_steps([
        {"action": "fill", "target": {"label": "P"}, "value": "${secret:NOPE}"},
    ], secret_names={"OTHER"})
    assert steps is None
    assert "NOPE" in err["message"]


def test_target_selector_rules():
    # exactly one selector key
    _, err = validate_steps(
        [{"action": "click", "target": {"css": "#a", "text": "b"}}],
        secret_names=set())
    assert err is not None and "exactly one" in err["message"]
    # name only valid with role
    _, err = validate_steps(
        [{"action": "click", "target": {"css": "#a", "name": "x"}}],
        secret_names=set())
    assert err is not None
    # role+name ok
    steps, err = validate_steps(
        [{"action": "click", "target": {"role": "button", "name": "Go"}}],
        secret_names=set())
    assert err is None


def test_required_fields_per_action():
    cases = [
        ({"action": "goto"}, "url"),
        ({"action": "click"}, "target"),
        ({"action": "fill", "target": {"css": "#a"}}, "value"),
        ({"action": "select", "target": {"css": "#a"}}, "option"),
        ({"action": "press"}, "key"),
        ({"action": "expect_text"}, "text"),
        ({"action": "screenshot"}, "name"),
    ]
    for step, field in cases:
        steps, err = validate_steps([step], secret_names=set())
        assert steps is None, step
        assert field in err["field"] or field in err["message"], (step, err)


def test_expect_url_exactly_one_matcher():
    for step in ({"action": "expect_url"},
                 {"action": "expect_url", "contains": "a", "equals": "b"}):
        steps, err = validate_steps([step], secret_names=set())
        assert steps is None


def test_wait_for_state_and_timeout():
    _, err = validate_steps(
        [{"action": "wait_for", "target": {"css": "#a"}, "state": "bogus"}],
        secret_names=set())
    assert err is not None
    _, err = validate_steps(
        [{"action": "wait_for", "target": {"css": "#a"}, "timeout_ms": -5}],
        secret_names=set())
    assert err is not None


def test_screenshot_name_charset():
    _, err = validate_steps(
        [{"action": "screenshot", "name": "bad name!"}], secret_names=set())
    assert err is not None
    steps, err = validate_steps(
        [{"action": "screenshot", "name": "ok-name_1"}], secret_names=set())
    assert err is None


# ── validate_secrets ────────────────────────────────────────────────────────


def test_validate_secrets_ok_and_limits():
    secrets, err = validate_secrets({"MY_KEY": "v1", "OTHER_2": "v2"})
    assert err is None and secrets == {"MY_KEY": "v1", "OTHER_2": "v2"}

    _, err = validate_secrets({"lowercase": "v"})
    assert err is not None
    _, err = validate_secrets({"A" * 65: "v"})
    assert err is not None
    _, err = validate_secrets({"K": ""})
    assert err is not None
    _, err = validate_secrets({"K": "x" * 2000})
    assert err is not None
    _, err = validate_secrets("not-a-dict")
    assert err is not None
    _, err = validate_secrets({f"S{i}": "v" for i in range(21)})
    assert err is not None


def test_validate_secrets_none_ok():
    secrets, err = validate_secrets(None)
    assert secrets == {} and err is None


# ── validate_mode_fields ────────────────────────────────────────────────────


def test_mode_field_matrix():
    assert validate_mode_fields("scenario", {"steps", "secrets"}) is None
    assert validate_mode_fields("scenario", {"crawl_depth"}) is not None
    assert validate_mode_fields("smoke", {"configuration", "target_url"}) is None
    assert validate_mode_fields("smoke", {"steps"}) is not None
    assert validate_mode_fields("smoke", {"secrets"}) is not None
    assert validate_mode_fields("smoke", {"allow_submit"}) is not None
