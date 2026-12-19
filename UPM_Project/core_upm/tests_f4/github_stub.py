"""Local GitHub API fixture used only by the isolated F4 acceptance stack."""
import base64
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse


HEAD = "a" * 40
TREE = "b" * 40
BLOB = "c" * 40
SOURCE = "def one():\n    return 1\n\ndef two():\n    return 2\n"


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        base = "/repos/example/fixture"
        fixtures = {
            f"{base}/commits/main": {"sha": HEAD},
            f"{base}/git/commits/{HEAD}": {"sha": HEAD, "tree": {"sha": TREE}, "parents": []},
            f"{base}/git/trees/{TREE}": {"truncated": False, "tree": [
                {"type": "blob", "path": "module.py", "sha": BLOB, "size": len(SOURCE)}
            ]},
            f"{base}/git/blobs/{BLOB}": {"sha": BLOB, "encoding": "base64",
                                        "content": base64.b64encode(SOURCE.encode()).decode()},
        }
        response = fixtures.get(path)
        status = 200 if response is not None else 404
        body = json.dumps(response if response is not None else {"message": "Fixture path not found"}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8001), FixtureHandler).serve_forever()
