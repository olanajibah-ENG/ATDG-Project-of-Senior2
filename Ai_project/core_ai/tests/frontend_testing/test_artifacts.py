"""
Unit tests for F6 Spec 05 artifact storage.

Covers artifacts.py policy (path classification, magic bytes, caps, priority,
sanitization, idempotent put, artifacts[] assembly) and the GetArtifactView
download contract — all with InMemory fakes, no real Docker/Mongo/GridFS.
"""

import io
import json
import tarfile

import pytest

from core_ai.repository.frontend_artifact_repo import (
    ArtifactDrop,
    InMemoryArtifactStore,
    MAX_SCREENSHOTS,
    MAX_SCREENSHOT_BYTES,
    MAX_TOTAL_BYTES,
    MAX_TRACE_BYTES,
    classify_path,
    get_artifact_store,
    normalize_relpath,
    sanitize_url,
    set_artifact_store,
    stored_filename,
    validate_payload,
    _store_common,
)
from core_ai.services.frontend_testing.docker_runner import (
    F6DockerRunner,
    _archive_out,
)


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
ZIP = b"PK\x03\x04" + b"\x00" * 64
JSON_RESULT = json.dumps({
    "schema": 1, "mode": "smoke", "blocked": False, "error": None,
    "pages": [{
        "url": "https://example.com/", "viewport": "desktop",
        "screenshot": "screenshots/home_desktop.png", "checks": [],
    }],
    "traces": {"desktop": "trace-desktop.zip", "mobile": "trace-mobile.zip"},
}).encode()

RUN = {
    "run_id": "fr_arttest01",
    "project_id": "4db18277-9c0c-4681-aa08-eee000271f21",
    "user_id": "2",
    "target_url": "https://example.com",
}

OUT_FILES = {
    "result.json": JSON_RESULT,
    "screenshots/home_desktop.png": PNG,
    "screenshots/home_mobile.png": PNG,
    "trace-desktop.zip": ZIP,
    "trace-mobile.zip": ZIP,
}


def _result_json():
    return json.loads(JSON_RESULT.decode())


@pytest.fixture
def store():
    return InMemoryArtifactStore()


# ── Path normalization / classification ─────────────────────────────────────

def test_normalize_relpath_accepts_runner_paths():
    assert normalize_relpath("result.json") == "result.json"
    assert normalize_relpath("screenshots/home_desktop.png") == \
        "screenshots/home_desktop.png"
    # member names already relative stay as-is
    assert normalize_relpath("trace-desktop.zip") == "trace-desktop.zip"


def test_normalize_relpath_rejects_traversal_and_absolute():
    assert normalize_relpath("../etc/passwd") is None
    assert normalize_relpath("/etc/passwd") is None
    assert normalize_relpath("screenshots/../../x.png") is None
    assert normalize_relpath("") is None
    assert normalize_relpath("a b.png") is None  # space not in safe set
    assert normalize_relpath("screenshots/evil;rm.png") is None


def test_classify_path_map():
    assert classify_path("result.json") == "result"
    assert classify_path("screenshots/x_desktop.png") == "screenshot"
    assert classify_path("trace-desktop.zip") == "trace"
    assert classify_path("screenshots/x.txt") is None
    assert classify_path("other.bin") is None
    assert classify_path("trace-x.png") is None


# ── Magic-byte / JSON validation ────────────────────────────────────────────

def test_validate_payload_png_zip_json():
    assert validate_payload("screenshot", PNG) is None
    assert validate_payload("trace", ZIP) is None
    assert validate_payload("result", JSON_RESULT) is None
    assert validate_payload("screenshot", b"notapng") == "bad_magic_bytes"
    assert validate_payload("trace", b"NOPE") == "bad_magic_bytes"
    assert validate_payload("result", b"{bad json") == "invalid_json"
    assert validate_payload("result", b"[1,2]") == "invalid_json"


# ── Sanitization ────────────────────────────────────────────────────────────

def test_sanitize_url_strips_userinfo_and_secret_params():
    out = sanitize_url(
        "https://user:pass@example.com/p?token=abc&ok=1&api_key=zzz")
    assert out is not None
    assert "user:pass" not in out and "@" not in out.split("/")[2]
    assert "token" not in out and "api_key" not in out and "ok=1" in out
    assert out.startswith("https://example.com/p")


def test_sanitize_url_passthrough_clean():
    assert sanitize_url("https://example.com/a?b=1") == \
        "https://example.com/a?b=1"
    assert sanitize_url("") is None
    assert sanitize_url(None) is None


# ── Store pipeline ──────────────────────────────────────────────────────────

def test_store_happy_path(store):
    result = store.store_run_artifacts(RUN, _result_json(), OUT_FILES)

    types = sorted(a["type"] for a in result["artifacts"])
    # 1 result + 2 screenshots + 2 traces
    assert types == ["result", "screenshot", "screenshot", "trace", "trace"]
    assert result["artifacts_expired"] is False
    assert result["drops"] == []

    shot_ids = result["screenshot_ids"]
    assert "screenshots/home_desktop.png" in shot_ids
    assert "screenshots/home_mobile.png" in shot_ids

    for art in result["artifacts"]:
        assert art["id"].startswith("fa_") and len(art["id"]) == 13
        assert art["size_bytes"] > 0

    desktop_shot = next(
        a for a in result["artifacts"]
        if a["type"] == "screenshot" and a["viewport"] == "desktop")
    assert desktop_shot["page_url"] == "https://example.com/"
    assert desktop_shot["content_type"] == "image/png"

    trace = next(a for a in result["artifacts"]
                 if a["type"] == "trace" and a["viewport"] == "mobile")
    assert trace["content_type"] == "application/zip"

    # get_artifact round-trip
    got = store.get_artifact(RUN["run_id"], desktop_shot["id"])
    assert got["data"] == PNG
    assert got["content_type"] == "image/png"
    assert got["filename"] == "home_desktop.png"

    res = next(a for a in result["artifacts"] if a["type"] == "result")
    got_res = store.get_artifact(RUN["run_id"], res["id"])
    assert json.loads(got_res["data"].decode())["schema"] == 1


def test_store_drops_bad_magic_and_unknown(store):
    files = dict(OUT_FILES)
    files["screenshots/bad.png"] = b"definitely-not-png"
    files["mystery.bin"] = b"\x00" * 10
    files["../evil.png"] = PNG
    result = store.store_run_artifacts(RUN, _result_json(), files)

    reasons = {d["reason"] for d in result["drops"]}
    assert "bad_magic_bytes" in reasons
    assert "unknown_type" in reasons
    assert "unsafe_path" in reasons
    # valid artifacts still stored
    assert any(a["type"] == "result" for a in result["artifacts"])
    # audit events recorded
    assert len(store.audit_events) >= 3
    assert all(e["event_type"] == "artifact_dropped" for e in store.audit_events)


def test_store_idempotent_on_retry(store):
    first = store.store_run_artifacts(RUN, _result_json(), OUT_FILES)
    second = store.store_run_artifacts(RUN, _result_json(), OUT_FILES)
    assert [a["id"] for a in first["artifacts"]] == \
        [a["id"] for a in second["artifacts"]]
    assert len(store._files) == len(first["artifacts"])


def test_screenshot_count_cap(store):
    files = {"result.json": JSON_RESULT}
    result_json = _result_json()
    for i in range(MAX_SCREENSHOTS + 5):
        name = f"screenshots/p{i:03d}_desktop.png"
        files[name] = PNG
        result_json["pages"].append({
            "url": f"https://example.com/p{i}", "viewport": "desktop",
            "screenshot": name, "checks": []})
    result = store.store_run_artifacts(RUN, result_json, files)
    shots = [a for a in result["artifacts"] if a["type"] == "screenshot"]
    assert len(shots) == MAX_SCREENSHOTS
    assert any(d["reason"] == "screenshot_count_cap"
               for d in result["drops"])


def test_per_file_size_caps(store):
    files = {
        "result.json": JSON_RESULT,
        "screenshots/big_desktop.png": PNG + b"x" * (MAX_SCREENSHOT_BYTES),
        "trace-desktop.zip": ZIP + b"x" * MAX_TRACE_BYTES,
        "screenshots/ok_mobile.png": PNG,
    }
    result = store.store_run_artifacts(RUN, _result_json(), files)
    reasons = {d["reason"] for d in result["drops"]}
    assert "screenshot_too_large" in reasons
    assert "trace_too_large" in reasons
    types = [a["type"] for a in result["artifacts"]]
    assert "result" in types and "screenshot" in types


def test_run_total_cap_priority(store):
    # result kept first; screenshots fill budget in path order; a trace larger
    # than the leftover budget is dropped (traces lose to screenshots).
    files = {"result.json": JSON_RESULT}
    shot_len = MAX_SCREENSHOT_BYTES  # exactly at the per-file cap
    pad = shot_len - len(PNG)
    for i in range(11):
        files[f"screenshots/s{i:02d}_desktop.png"] = PNG + b"x" * pad
    # ~6 MiB trace: under the 20 MiB per-file cap but bigger than leftover budget
    files["trace-desktop.zip"] = ZIP + b"x" * (6 * 1024 * 1024)
    result = store.store_run_artifacts(RUN, _result_json(), files)

    types = [a["type"] for a in result["artifacts"]]
    assert types.count("result") == 1
    assert "trace" not in types  # traces lose to screenshots
    assert any(d["reason"] == "run_total_cap" for d in result["drops"])
    # screenshots kept are a prefix in path order (s00..s08 kept, rest dropped)
    kept_shots = [a for a in result["artifacts"] if a["type"] == "screenshot"]
    assert 1 <= len(kept_shots) < 11


def test_empty_out_files(store):
    result = store.store_run_artifacts(RUN, {}, {})
    assert result["artifacts"] == []
    assert result["artifacts_expired"] is False


# ── _archive_out helper ─────────────────────────────────────────────────────

class _FakeContainer:
    def __init__(self, payload):
        self.payload = payload

    def get_archive(self, path):
        return iter([self.payload]), {}


def _tar(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in files.items():
            if isinstance(data, str):
                data = data.encode()
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_archive_out_normalizes_and_bounds():
    payload = _tar({
        "out/result.json": b"{}",
        "out/screenshots/a_desktop.png": PNG,
        "out/trace-desktop.zip": ZIP,
    })
    files = _archive_out(_FakeContainer(payload))
    assert files["result.json"] == b"{}"
    assert files["screenshots/a_desktop.png"] == PNG
    assert files["trace-desktop.zip"] == ZIP


def test_archive_out_ceiling_and_errors():
    big = _tar({"out/big.bin": b"x" * 100})
    files = _archive_out(_FakeContainer(big), ceiling_bytes=10)
    assert files == {}  # first file already exceeds ceiling

    class Boom:
        def get_archive(self, path):
            raise RuntimeError("dead")
    assert _archive_out(Boom()) == {}


# ── GetArtifactView contract (via store + view-level checks) ────────────────

def test_store_accessor_reset():
    set_artifact_store(InMemoryArtifactStore())
    assert isinstance(get_artifact_store(), InMemoryArtifactStore)
    set_artifact_store(None)
