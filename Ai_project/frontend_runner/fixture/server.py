"""F6 acceptance fixture HTTP server.

Planted fault pages for GATE C smoke verification:
  /           — broken image (img src='/missing.png'), has title + body
  /blank      — blank body (no meaningful elements, no text) → not_blank fails
  /notitle    — no <title> tag → title_present fails
  /jserror    — inline JS throws → no_js_errors fails
  /overflow   — 2000px wide div → no_horizontal_overflow fails
  /brokenlink — same-origin href pointing to /does-not-exist → broken_links fails
  /many       — 50 same-origin links for crawl-cap test
  /redirect-metadata — HTTP 302 to http://169.254.169.254/ → guard blocks
  /text       — text/plain response → non_html_root (exit 4)
  /one, /p0../p49 — normal crawl target pages
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_BASE = "<!doctype html><html><head><title>{title}</title></head><body>{body}</body></html>"


def _page(title, body):
    return _BASE.format(title=title, body=body).encode()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]

        if path == "/blank":
            # not_blank fails: empty body, no visible elements
            body = b"<!doctype html><html><head><title>Blank</title></head><body></body></html>"
            self._send(200, "text/html", body)

        elif path == "/notitle":
            # title_present fails: <title> is empty
            body = b"<!doctype html><html><head><title></title></head><body><p>No title here</p></body></html>"
            self._send(200, "text/html", body)

        elif path == "/jserror":
            # no_js_errors fails: throws immediately on load
            body = _page(
                "JS Error Page",
                "<p>This page has a JS error</p>"
                "<script>throw new Error('planted_js_fault');</script>",
            )
            self._send(200, "text/html", body)

        elif path == "/overflow":
            # no_horizontal_overflow fails
            body = _page(
                "Overflow",
                "<div style='width:2000px;background:red'>wide content forces scroll</div>",
            )
            self._send(200, "text/html", body)

        elif path == "/brokenlink":
            # broken_links fails: href to /does-not-exist returns 404
            body = _page(
                "Broken Link",
                "<p>Page with broken link</p>"
                "<a href='/does-not-exist'>dead link</a>",
            )
            self._send(200, "text/html", body)

        elif path == "/many":
            # 50 same-origin links — crawl cap test
            links = "".join(f"<a href='/p{i}'>P{i}</a>" for i in range(50))
            body = _page("Many Links", f"<p>50 links below</p>{links}")
            self._send(200, "text/html", body)

        elif path == "/redirect-metadata":
            # Guard blocks: redirect to link-local metadata address
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/")
            self.end_headers()

        elif path == "/text":
            # non_html_root: plain text response
            body = b"This is plain text, not HTML."
            self._send(200, "text/plain", body)

        elif path == "/login":
            # Spec 07 scenario fixture: simple login form (GET).
            body = _page(
                "Login",
                "<h1>Login</h1>"
                "<form method='post' action='/login'>"
                "<label for='username'>Username</label>"
                "<input id='username' name='username' type='text'>"
                "<label for='password'>Password</label>"
                "<input id='password' name='password' type='password'>"
                "<button type='submit'>Sign in</button>"
                "</form>",
            )
            self._send(200, "text/html", body)

        elif path == "/dashboard":
            # Spec 07 scenario fixture: post-login landing page.
            body = _page(
                "Dashboard",
                "<h1>Dashboard</h1>"
                "<p>Welcome back, tester.</p>"
                "<a href='/login'>Sign out</a>",
            )
            self._send(200, "text/html", body)

        elif path == "/does-not-exist":
            self._send(404, "text/html", b"<html><body>Not Found</body></html>")

        elif path.startswith("/p"):
            body = _page(f"Page {path}", f"<p>Crawl page {path}</p>")
            self._send(200, "text/html", body)

        elif path == "/missing.png":
            self._send(404, "text/html", b"<html><body>Not Found</body></html>")

        else:
            # Root and /one: has broken image (missing.png returns 404)
            body = _page(
                "F6 Fixture",
                "<h1>F6 Smoke Fixture</h1>"
                "<p>Public fixture page</p>"
                "<img src='/missing.png'>"
                "<a href='/one'>One</a>",
            )
            self._send(200, "text/html", body)

    def do_POST(self):
        # Spec 07: /login accepts any non-empty credentials → /dashboard.
        path = self.path.split("?", 1)[0]
        if path == "/login":
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8", "replace")
            from urllib.parse import parse_qs
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            if form.get("username") and form.get("password"):
                self.send_response(302)
                self.send_header("Location", "/dashboard")
                self.end_headers()
                return
        self._send(400, "text/html", b"<html><body>Bad Request</body></html>")

    def _send(self, status, ctype, body):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
