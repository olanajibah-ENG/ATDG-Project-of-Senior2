"""F6 Spec 03 — Egress proxy configuration.

Reads F6_PROXY_LISTEN_PORT and F6_PROXY_MAX_CONN from the environment,
validates both on import, and exits non-zero immediately if either is invalid.
No third-party dependencies.
"""

import os
import sys

# ---------------------------------------------------------------------------
# F6_PROXY_LISTEN_PORT — TCP port the proxy binds to (default 3128)
# ---------------------------------------------------------------------------
_raw_port = os.environ.get("F6_PROXY_LISTEN_PORT", "3128")
try:
    LISTEN_PORT: int = int(_raw_port)
    if not (1 <= LISTEN_PORT <= 65535):
        raise ValueError("out of range")
except (ValueError, TypeError):
    print(
        f"[f6_egress_proxy] ERROR: F6_PROXY_LISTEN_PORT={_raw_port!r} is not a valid TCP port (1–65535).",
        file=sys.stderr,
    )
    sys.exit(1)

# ---------------------------------------------------------------------------
# F6_PROXY_MAX_CONN — maximum concurrent CONNECT tunnels (default 100)
# ---------------------------------------------------------------------------
_raw_conn = os.environ.get("F6_PROXY_MAX_CONN", "100")
try:
    MAX_CONN: int = int(_raw_conn)
    if MAX_CONN < 1:
        raise ValueError("must be positive")
except (ValueError, TypeError):
    print(
        f"[f6_egress_proxy] ERROR: F6_PROXY_MAX_CONN={_raw_conn!r} is not a positive integer.",
        file=sys.stderr,
    )
    sys.exit(1)
