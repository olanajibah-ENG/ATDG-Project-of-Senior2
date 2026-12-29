# Merged by tgeval_lite/merge_unit_tests.py — do not edit
# arm: raw | row: django__django-13551-72 | units: 2 | planned: 3

# ─────────────────────────────────────────────
# unit: django/contrib/auth/tokens.py::PasswordResetTokenGenerator.__init__  (0000_00.py)
import pytest
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator


def test_PasswordResetTokenGenerator___init____unit_1(monkeypatch):
    # contract: "self.secret = self.secret or settings.SECRET_KEY"
    # boundary: default secret comes from settings.SECRET_KEY
    monkeypatch.setattr(settings, "SECRET_KEY", "my-test-secret")
    token = PasswordResetTokenGenerator()
    assert token.secret == "my-test-secret"


def test_PasswordResetTokenGenerator___init____unit_2(monkeypatch):
    # contract: "self.algorithm = self.algorithm or settings.DEFAULT_HASHING_ALGORITHM"
    # boundary: default algorithm comes from settings.DEFAULT_HASHING_ALGORITHM
    monkeypatch.setattr(settings, "DEFAULT_HASHING_ALGORITHM", "sha256")
    token = PasswordResetTokenGenerator()
    assert token.algorithm == "sha256"


def test_PasswordResetTokenGenerator___init____unit_3(monkeypatch):
    # both settings overridden; verify both attributes are set accordingly
    monkeypatch.setattr(settings, "SECRET_KEY", "custom-secret")
    monkeypatch.setattr(settings, "DEFAULT_HASHING_ALGORITHM", "md5")
    token = PasswordResetTokenGenerator()
    # contract: "self.secret = self.secret or settings.SECRET_KEY"
    # contract: "self.algorithm = self.algorithm or settings.DEFAULT_HASHING_ALGORITHM"
    assert token.secret == "custom-secret"
    assert token.algorithm == "md5"

# ─────────────────────────────────────────────
# unit: django/contrib/auth/tokens.py::PasswordResetTokenGenerator.check_token  (0000_02.py)
"""pytest unit tests for PasswordResetTokenGenerator.check_token"""

def _make_user():

    class _User:
        pass
    return _User()

def test_PasswordResetTokenGenerator_check_token__unit_1():
    gen = PasswordResetTokenGenerator()
    assert gen.check_token(None, 'any-token') is False
    assert gen.check_token('', 'any-token') is False

def test_PasswordResetTokenGenerator_check_token__unit_2():
    gen = PasswordResetTokenGenerator()
    assert gen.check_token(_make_user(), None) is False
    assert gen.check_token(_make_user(), '') is False

def test_PasswordResetTokenGenerator_check_token__unit_3():
    gen = PasswordResetTokenGenerator()
    assert gen.check_token(_make_user(), 'abc123') is False

def test_PasswordResetTokenGenerator_check_token__unit_4():
    gen = PasswordResetTokenGenerator()
    import time
    ts = int(time.time())
    valid_token = gen._make_token_with_timestamp(_make_user(), ts)
    assert gen.check_token(_make_user(), valid_token) is True

