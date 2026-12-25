"""F6 Spec 07 runner-side scenario contract tests (no browser needed)."""

import base64
import json
import os

import pytest

from frontend_runner.runner import decode_spec
from frontend_runner.modes import MODES
from frontend_runner.modes.scenario import (
    _load_secrets,
    _redact,
    _resolve_secret,
)


def _spec(**over):
    spec = {
        "schema": 1,
        "run_id": "fr_sc001",
        "mode": "scenario",
        "target_url": "https://example.com",
        "steps": [
            {"action": "goto", "url": "/login"},
            {"action": "fill", "target": {"label": "Password"},
             "value": "${secret:PW}"},
            {"action": "click", "target": {"role": "button", "name": "Sign in"}},
        ],
        "allow_submit": True,
        "step_timeout_ms": 5000,
    }
    spec.update(over)
    return spec


def set_spec(monkeypatch, spec):
    raw = base64.b64encode(json.dumps(spec).encode()).decode()
    monkeypatch.setenv("F6_RUN_SPEC_B64", raw)


def test_scenario_registered_in_modes():
    assert set(MODES) == {"smoke", "scenario"}


def test_decode_scenario_spec(monkeypatch):
    set_spec(monkeypatch, _spec(viewports=[{"name": "desktop"}]))
    out = decode_spec()
    assert out["mode"] == "scenario"
    assert out["steps"] == _spec()["steps"]
    assert out["allow_submit"] is True
    assert out["step_timeout_ms"] == 5000
    assert [v["name"] for v in out["viewports"]] == ["desktop"]
    assert "crawl_depth" not in out and "max_pages" not in out


def test_decode_scenario_default_viewport_and_no_step_timeout(monkeypatch):
    spec = _spec()
    del spec["step_timeout_ms"]
    set_spec(monkeypatch, spec)
    out = decode_spec()
    assert [v["name"] for v in out["viewports"]] == ["desktop"]
    assert "step_timeout_ms" not in out


def test_scenario_rejects_smoke_fields(monkeypatch):
    set_spec(monkeypatch, _spec(crawl_depth=1))
    with pytest.raises(Exception):
        decode_spec()


def test_smoke_rejects_scenario_fields(monkeypatch):
    set_spec(monkeypatch, {
        "schema": 1, "run_id": "fr_x", "mode": "smoke",
        "target_url": "https://example.com",
        "crawl_depth": 0, "steps": [{"action": "goto", "url": "/"}],
    })
    with pytest.raises(Exception):
        decode_spec()


@pytest.mark.parametrize("steps", [[], [{"action": "bogus"}],
                                    [{"action": "goto"}] * 31])
def test_scenario_step_validation(monkeypatch, steps):
    set_spec(monkeypatch, _spec(steps=steps))
    with pytest.raises(Exception):
        decode_spec()


def test_scenario_viewports_subset_and_dedup(monkeypatch):
    set_spec(monkeypatch, _spec(viewports=[
        {"name": "mobile"}, {"name": "desktop"}, {"name": "mobile"}]))
    with pytest.raises(Exception):
        decode_spec()
    set_spec(monkeypatch, _spec(viewports=[{"name": "mobile"},
                                           {"name": "desktop"}]))
    out = decode_spec()
    assert [v["name"] for v in out["viewports"]] == ["mobile", "desktop"]


def test_step_timeout_bounds(monkeypatch):
    set_spec(monkeypatch, _spec(step_timeout_ms=999))
    with pytest.raises(Exception):
        decode_spec()
    set_spec(monkeypatch, _spec(step_timeout_ms=30001))
    with pytest.raises(Exception):
        decode_spec()


# ── secret helpers ──────────────────────────────────────────────────────────


def test_load_secrets_env(monkeypatch):
    monkeypatch.delenv("F6_SECRETS_B64", raising=False)
    assert _load_secrets() == {}
    payload = base64.b64encode(json.dumps({"PW": "s3cret!"}).encode()).decode()
    monkeypatch.setenv("F6_SECRETS_B64", payload)
    assert _load_secrets() == {"PW": "s3cret!"}
    monkeypatch.setenv("F6_SECRETS_B64", "!!!bad!!!")
    assert _load_secrets() == {}


def test_resolve_secret():
    secrets = {"PW": "s3cret!"}
    assert _resolve_secret("${secret:PW}", secrets) == ("s3cret!", None)
    assert _resolve_secret("${secret:NOPE}", secrets) == (None, "NOPE")
    assert _resolve_secret("literal", secrets) == ("literal", None)
    assert _resolve_secret(123, secrets) == (123, None)


def test_redact_masks_values():
    secrets = {"PW": "sup3r-secret-value"}
    assert _redact("filled sup3r-secret-value ok", secrets) == "filled *** ok"
    assert _redact(None, secrets) is None
    assert _redact("nothing", secrets) == "nothing"
