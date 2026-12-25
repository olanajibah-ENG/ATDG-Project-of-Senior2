"""Unit tests for Spec 08 page_context (bounded text-only context pack)."""

import io
from unittest.mock import Mock, patch

from core_ai.services.frontend_testing import page_context


SAMPLE_HTML = """<!doctype html><html><head><title>Login - Example</title>
<style>body{color:red}</style><script>evil()</script></head>
<body>
<h1>Sign in</h1>
<p>Welcome back</p>
<form action="/login" method="post">
  <label for="username">Email</label>
  <input id="username" name="username" type="text" required>
  <label for="pw">Password</label>
  <input id="pw" name="password" type="password">
  <input type="hidden" name="csrf" value="SECRET_TOKEN_XYZ">
  <button type="submit">Sign in</button>
</form>
<a href="/about">About us</a>
</body></html>"""


def test_extract_pack_collects_text_only():
    pack = page_context._extract_pack(SAMPLE_HTML, 16000)
    assert "title: Login - Example" in pack
    assert "Sign in" in pack
    assert "Email" in pack or "email" in pack.lower()
    # scripts/styles/hidden inputs/values never leak
    assert "evil()" not in pack
    assert "color:red" not in pack
    assert "SECRET_TOKEN_XYZ" not in pack
    assert "password" in pack  # field TYPE metadata is allowed
    # value attributes never collected
    assert "value=" not in pack


def test_extract_pack_truncates():
    pack = page_context._extract_pack(SAMPLE_HTML, 60)
    assert len(pack) <= 60


def test_collect_blocked_url_returns_warning():
    pack, warn = page_context.collect("http://localhost:8080/admin")
    assert pack is None
    assert warn == "invalid_target_url"


def _fake_response(status=200, ctype="text/html", body=b"<html><body><h1>Hi</h1></body></html>"):
    resp = Mock()
    resp.status_code = status
    resp.headers = {"Content-Type": ctype}
    resp.iter_content = lambda chunk_size=65536: iter([body])
    resp.close = Mock()
    return resp


def test_collect_success_public_ip():
    with patch("core_ai.services.frontend_testing.page_context.requests.get",
               return_value=_fake_response()) as get:
        pack, warn = page_context.collect("http://8.8.8.8/")
    assert warn is None
    assert pack is not None and "Hi" in pack
    assert get.call_args.kwargs["timeout"] > 0
    assert get.call_args.kwargs["allow_redirects"] is True


def test_collect_non_html_returns_warning():
    with patch("core_ai.services.frontend_testing.page_context.requests.get",
               return_value=_fake_response(ctype="application/json")):
        pack, warn = page_context.collect("http://8.8.8.8/api")
    assert pack is None
    assert warn == "not_html"


def test_collect_fetch_error_returns_warning():
    import requests as req
    with patch("core_ai.services.frontend_testing.page_context.requests.get",
               side_effect=req.ConnectionError("down")):
        pack, warn = page_context.collect("http://8.8.8.8/")
    assert pack is None
    assert warn == "fetch_failed"
