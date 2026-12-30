from django.test import SimpleTestCase, override_settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator

def _make_user():

    class _User:
        pass
    return _User()

class HeldoutTests(SimpleTestCase):
    def test_PasswordResetTokenGenerator___init____unit_1(self):
        with override_settings(SECRET_KEY='my-test-secret'):
            token = PasswordResetTokenGenerator()
            assert token.secret == 'my-test-secret'

    def test_PasswordResetTokenGenerator___init____unit_2(self):
        import warnings as _warnings
        from django.utils.deprecation import RemovedInDjango40Warning as _warning
        with _warnings.catch_warnings():
            _warnings.filterwarnings('ignore', category=_warning, message='^The\\ DEFAULT_HASHING_ALGORITHM\\ transitional\\ setting\\ is\\ deprecated\\.\\ Support\\ for\\ it\\ and\\ tokens,\\ cookies,\\ sessions,\\ and\\ signatures\\ that\\ use\\ SHA\\-1\\ hashing\\ algorithm\\ will\\ be\\ removed\\ in\\ Django\\ 4\\.0\\.$')
            with override_settings(DEFAULT_HASHING_ALGORITHM='sha256'):
                token = PasswordResetTokenGenerator()
                assert token.algorithm == 'sha256'

    def test_PasswordResetTokenGenerator___init____unit_3(self):
        import warnings as _warnings
        from django.utils.deprecation import RemovedInDjango40Warning as _warning
        with _warnings.catch_warnings():
            _warnings.filterwarnings('ignore', category=_warning, message='^The\\ DEFAULT_HASHING_ALGORITHM\\ transitional\\ setting\\ is\\ deprecated\\.\\ Support\\ for\\ it\\ and\\ tokens,\\ cookies,\\ sessions,\\ and\\ signatures\\ that\\ use\\ SHA\\-1\\ hashing\\ algorithm\\ will\\ be\\ removed\\ in\\ Django\\ 4\\.0\\.$')
            with override_settings(SECRET_KEY='custom-secret', DEFAULT_HASHING_ALGORITHM='md5'):
                token = PasswordResetTokenGenerator()
                assert token.secret == 'custom-secret'
                assert token.algorithm == 'md5'

    def test_PasswordResetTokenGenerator_check_token__unit_1(self):
        gen = PasswordResetTokenGenerator()
        assert gen.check_token(None, 'any-token') is False
        assert gen.check_token('', 'any-token') is False

    def test_PasswordResetTokenGenerator_check_token__unit_2(self):
        gen = PasswordResetTokenGenerator()
        assert gen.check_token(_make_user(), None) is False
        assert gen.check_token(_make_user(), '') is False

    def test_PasswordResetTokenGenerator_check_token__unit_3(self):
        gen = PasswordResetTokenGenerator()
        assert gen.check_token(_make_user(), 'abc123') is False

    def test_PasswordResetTokenGenerator_check_token__unit_4(self):
        gen = PasswordResetTokenGenerator()
        import time
        ts = int(time.time())
        valid_token = gen._make_token_with_timestamp(_make_user(), ts)
        assert gen.check_token(_make_user(), valid_token) is True
