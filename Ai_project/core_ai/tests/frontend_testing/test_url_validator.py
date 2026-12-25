"""
Unit tests for F6 URL validator (SSRF L1).
"""

import pytest
from unittest.mock import patch

from core_ai.services.frontend_testing.errors import ApiError
from core_ai.services.frontend_testing.url_validator import validate_target_url


@pytest.mark.parametrize("url", [
    "https://93.184.216.34",
    "https://93.184.216.34:443",
    "http://93.184.216.34",
    "http://93.184.216.34:80",
])
def test_allowed_public_urls(url):
    validate_target_url(url)


@pytest.mark.parametrize("url", [
    "http://localhost", "http://localhost:80", "http://localhost.localdomain",
    "http://127.0.0.1", "http://127.0.0.1:80", "http://[::1]:80",
    "http://10.0.0.1", "http://172.16.0.1:80", "http://192.168.1.1",
    "http://169.254.1.1", "http://169.254.169.254", "http://0.0.0.0",
    "http://[fc00::1]:80", "http://[fe80::1]:80",
])
def test_blocked_addresses(url):
    with pytest.raises(ApiError) as exc:
        validate_target_url(url)
    assert exc.value.code == "validation_error"


@pytest.mark.parametrize("url", [
    "ftp://example.com", "file:///etc/passwd", "javascript://example.com",
])
def test_invalid_scheme(url):
    with pytest.raises(ApiError):
        validate_target_url(url)


@pytest.mark.parametrize("url", [
    "https://example.com:8443", "http://example.com:8080", "https://example.com:3000",
])
def test_invalid_ports(url):
    with pytest.raises(ApiError) as exc:
        validate_target_url(url)
    assert "port" in exc.value.message.lower()


@pytest.mark.parametrize("url", [
    "not-a-url", "://example.com", "", "http://",
])
def test_invalid_formats(url):
    with pytest.raises(ApiError):
        validate_target_url(url)


def test_rejects_userinfo():
    with pytest.raises(ApiError) as exc:
        validate_target_url("https://user:password@example.com")
    assert "username" in exc.value.message.lower() or "password" in exc.value.message.lower()


def test_rejects_url_over_2048_characters():
    url = "https://example.com/" + ("a" * 2048)
    with pytest.raises(ApiError) as exc:
        validate_target_url(url)
    assert "2048" in exc.value.message


@patch("core_ai.services.frontend_testing.url_validator.socket.getaddrinfo")
def test_domain_name_resolution_is_checked(mock_getaddrinfo):
    mock_getaddrinfo.return_value = [(2, 1, 6, "", ("93.184.216.34", 443))]
    validate_target_url("https://example.com")
    mock_getaddrinfo.assert_called_once()


@patch("core_ai.services.frontend_testing.url_validator.socket.getaddrinfo")
def test_domain_resolving_to_private_is_blocked(mock_getaddrinfo):
    mock_getaddrinfo.return_value = [(2, 1, 6, "", ("10.20.30.40", 443))]
    with pytest.raises(ApiError):
        validate_target_url("https://internal.example")
