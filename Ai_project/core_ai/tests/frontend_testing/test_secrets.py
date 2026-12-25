"""Unit tests for F6 Spec 07 secrets service + secret repo."""

import base64
import io
import json
import zipfile
from datetime import datetime, timedelta

import pytest
from django.test import override_settings
from cryptography.fernet import Fernet

from core_ai.services.frontend_testing import secrets as f6_secrets
from core_ai.repository.frontend_secret_repo import (
    InMemorySecretRepo,
    set_secret_repo,
)

FERNET_KEY = Fernet.generate_key().decode("ascii")


@pytest.fixture
def secret_repo():
    repo = InMemorySecretRepo()
    set_secret_repo(repo)
    yield repo
    set_secret_repo(None)


@pytest.fixture
def f6_key():
    with override_settings(F6_SECRETS_KEY=FERNET_KEY):
        yield FERNET_KEY


# ── encrypt / decrypt / store / resolve / delete ────────────────────────────


def test_encrypt_decrypt_roundtrip(f6_key):
    enc = f6_secrets.encrypt_secrets({"A": "s3cret-value"})
    assert "s3cret-value" not in json.dumps(enc)
    assert enc["A"].startswith("gAAAA")
    assert f6_secrets.decrypt_secrets(enc) == {"A": "s3cret-value"}


def test_encrypt_requires_key():
    with override_settings(F6_SECRETS_KEY=""):
        with pytest.raises(RuntimeError):
            f6_secrets.encrypt_secrets({"A": "v"})


def test_store_resolve_delete(secret_repo, f6_key):
    f6_secrets.store_for_run("fr_1", "u1", {"PW": "hunter2"})
    doc = secret_repo.get_for_run("fr_1")
    assert doc is not None
    assert doc["user_id"] == "u1"
    assert "hunter2" not in json.dumps(doc["secrets"])
    assert f6_secrets.resolve_for_run("fr_1") == {"PW": "hunter2"}
    f6_secrets.delete_for_run("fr_1")
    assert secret_repo.get_for_run("fr_1") is None
    assert f6_secrets.resolve_for_run("fr_1") == {}


def test_expired_secret_not_resolved(secret_repo, f6_key):
    secret_repo.put("fr_old", "u", {"K": "tok"},
                    datetime.utcnow() - timedelta(seconds=1))
    assert secret_repo.get_for_run("fr_old") is None
    assert f6_secrets.resolve_for_run("fr_old") == {}


def test_delete_expired(secret_repo):
    secret_repo.put("fr_a", "u", {"K": "t"},
                    datetime.utcnow() - timedelta(seconds=5))
    secret_repo.put("fr_b", "u", {"K": "t"},
                    datetime.utcnow() + timedelta(hours=1))
    assert secret_repo.delete_expired() == 1
    assert secret_repo.get_for_run("fr_a") is None
    assert secret_repo.get_for_run("fr_b") is not None


def test_secrets_b64_roundtrip():
    raw = f6_secrets.secrets_b64({"PW": "p@ss w0rd!"})
    assert f6_secrets.parse_secrets_b64(raw) == {"PW": "p@ss w0rd!"}
    assert f6_secrets.parse_secrets_b64("") == {}
    assert f6_secrets.parse_secrets_b64("!!!not-b64!!!") == {}
    assert f6_secrets.parse_secrets_b64(base64.b64encode(b"[1]").decode()) == {}


# ── redaction ───────────────────────────────────────────────────────────────


def test_redact_text_and_json():
    secrets = {"PW": "sup3r-secret", "SHORT": "ab"}
    assert f6_secrets.redact_text("user typed sup3r-secret here",
                                  secrets) == "user typed *** here"
    # short values (<4 chars) are not redacted
    assert f6_secrets.redact_text("ab", secrets) == "ab"
    obj = {"steps": [{"message": "filled sup3r-secret"}],
           "nested": ["x", {"v": "sup3r-secret"}]}
    out = f6_secrets.redact_json_strings(obj, secrets)
    assert "sup3r-secret" not in json.dumps(out)


def test_redact_zip_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("trace.html", "<input value='sup3r-secret'>")
        # Binary entry carrying the secret bytes (e.g. captured POST body).
        zf.writestr("post.dat", b"\x00\x01password=sup3r-secret\xff\xfe")
        zf.writestr("bin.dat", b"\x00\x01binary")
    data = buf.getvalue()
    out = f6_secrets.redact_zip_bytes(data, {"PW": "sup3r-secret"})
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        assert "sup3r-secret" not in zf.read("trace.html").decode()
        assert b"sup3r-secret" not in zf.read("post.dat")
        assert b"***" in zf.read("post.dat")
        assert zf.read("bin.dat") == b"\x00\x01binary"
    # nothing to redact → same bytes back
    assert f6_secrets.redact_zip_bytes(data, {}) == data
    assert f6_secrets.redact_zip_bytes(b"not-a-zip", {"PW": "sup3r-secret"}) == b"not-a-zip"


def test_substitute_refs():
    assert f6_secrets.substitute_refs(
        "${secret:A}-x-${secret:B}", {"A": "1", "B": "2"}) == "1-x-2"
    # unknown refs left untouched
    assert f6_secrets.substitute_refs("${secret:NOPE}", {"A": "1"}) == "${secret:NOPE}"
    assert f6_secrets.has_secret_refs("${secret:A}") is True
    assert f6_secrets.has_secret_refs("plain") is False
