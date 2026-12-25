"""F6 runner input/output contract tests."""

import base64
import json
import os

import pytest

from frontend_runner.runner import decode_spec


VALID_SPEC = {
    "schema": 1,
    "run_id": "fr_123456789abc",
    "mode": "smoke",
    "target_url": "http://93.184.216.34:80",
    "crawl_depth": 1,
    "max_pages": 10,
    "viewports": [
        {"name": "desktop", "width": 1280, "height": 800, "mobile": False},
        {"name": "mobile", "width": 375, "height": 667, "mobile": True},
    ],
    "timeouts": {"navigation_ms": 30000, "total_ms": 150000},
    "user_agent": "ATDG-FrontendTester/1.0",
}


def set_spec(monkeypatch, spec):
    encoded = base64.b64encode(json.dumps(spec).encode("utf-8")).decode("ascii")
    monkeypatch.setenv("F6_RUN_SPEC_B64", encoded)


def test_decode_valid_spec(monkeypatch):
    set_spec(monkeypatch, VALID_SPEC)
    spec = decode_spec()
    assert spec["mode"] == "smoke"
    assert spec["crawl_depth"] == 1
    assert spec["max_pages"] == 10
    assert [v["name"] for v in spec["viewports"]] == ["desktop", "mobile"]


@pytest.mark.parametrize("field,value", [
    ("schema", 2),
    ("mode", "scenario"),
    ("crawl_depth", 2),
    ("max_pages", 11),
    ("target_url", "http://localhost:80"),
])
def test_invalid_spec_fields(monkeypatch, field, value):
    spec = dict(VALID_SPEC)
    spec[field] = value
    set_spec(monkeypatch, spec)
    with pytest.raises(Exception):
        decode_spec()


def test_unknown_field_rejected(monkeypatch):
    spec = dict(VALID_SPEC)
    spec["start_cmd"] = "echo unsafe"
    set_spec(monkeypatch, spec)
    with pytest.raises(Exception):
        decode_spec()


def test_missing_spec_rejected(monkeypatch):
    monkeypatch.delenv("F6_RUN_SPEC_B64", raising=False)
    with pytest.raises(Exception):
        decode_spec()
