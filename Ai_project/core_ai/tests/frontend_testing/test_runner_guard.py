"""F6 runner browser guard unit tests."""

import pytest

from frontend_runner.guard import GuardError, is_blocked_ip, validate_url


@pytest.mark.parametrize("url", [
    "http://localhost",
    "http://127.0.0.1:80",
    "http://10.0.0.1:80",
    "http://172.16.0.1:80",
    "http://192.168.1.1:80",
    "http://169.254.169.254",
    "http://[::1]:80",
    "http://[fc00::1]:80",
    "http://2130706433",
    "http://user:pass@example.com",
    "ftp://example.com",
    "https://example.com:8443",
])
def test_guard_blocks_unsafe_urls(url):
    with pytest.raises(GuardError):
        validate_url(url)


@pytest.mark.parametrize("url", [
    "http://93.184.216.34:80",
    "https://93.184.216.34:443",
])
def test_guard_allows_public_ip_literals(url):
    assert validate_url(url)["hostname"]


def test_blocked_ip_ranges():
    assert is_blocked_ip("127.0.0.1")
    assert is_blocked_ip("10.0.0.1")
    assert is_blocked_ip("172.16.0.1")
    assert is_blocked_ip("192.168.0.1")
    assert is_blocked_ip("169.254.169.254")
    assert is_blocked_ip("::1")
    assert is_blocked_ip("fc00::1")
    assert not is_blocked_ip("93.184.216.34")
