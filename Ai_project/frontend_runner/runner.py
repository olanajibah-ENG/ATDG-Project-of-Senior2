#!/usr/bin/env python3
"""F6 standalone smoke runner CLI."""

import base64
import json
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

try:
    from .guard import GuardError, validate_url
    from .modes import MODES
except ImportError:
    from guard import GuardError, validate_url
    from modes import MODES


VIEWPORTS = (
    {"name": "desktop", "width": 1280, "height": 800, "mobile": False},
    {"name": "mobile", "width": 375, "height": 667, "mobile": True},
)
SCENARIO_ACTIONS = frozenset({
    "goto", "click", "fill", "select", "check", "press", "wait_for",
    "expect_visible", "expect_text", "expect_url", "screenshot",
})
ALLOWED_FIELDS = {
    "schema", "run_id", "mode", "target_url", "crawl_depth", "max_pages",
    "viewports", "timeouts", "user_agent",
    # Spec 07 scenario fields
    "steps", "allow_submit", "step_timeout_ms",
}
SMOKE_ONLY_FIELDS = {"crawl_depth", "max_pages"}
SCENARIO_ONLY_FIELDS = {"steps", "allow_submit"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def result_error(code: str, message: str, details=None) -> dict:
    return {"code": code, "message": message, "details": details or {}}


def write_result(out_dir: Path, payload: dict) -> bool:
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


# ── F6 Spec 03: proxy validation helpers ─────────────────────────────────────

def validate_proxy_config(raw: str) -> dict:
    """Validate that raw is an http://host:port URL.

    Returns {"host": str, "port": int, "url": str} on success.
    Raises GuardError(code=invalid_proxy_config) on failure.
    """
    try:
        parsed = urlparse(raw)
    except Exception as exc:
        raise GuardError("F6_EGRESS_PROXY is not a valid URL.", {"code": "invalid_proxy_config"}) from exc

    if parsed.scheme != "http":
        raise GuardError(
            f"F6_EGRESS_PROXY scheme must be 'http', got '{parsed.scheme}'.",
            {"code": "invalid_proxy_config", "field": "scheme"},
        )
    if parsed.username is not None or parsed.password is not None:
        raise GuardError(
            "F6_EGRESS_PROXY must not contain credentials.",
            {"code": "invalid_proxy_config", "field": "userinfo"},
        )
    hostname = parsed.hostname
    if not hostname:
        raise GuardError(
            "F6_EGRESS_PROXY must contain a hostname.",
            {"code": "invalid_proxy_config", "field": "hostname"},
        )
    port = parsed.port if parsed.port else 80
    return {"host": hostname, "port": port, "url": raw}


def check_proxy_reachability(host: str, port: int, timeout: float = 5.0) -> None:
    """Open a TCP connection to host:port and close it immediately.

    Raises GuardError(code=proxy_unavailable) on OSError or timeout.
    """
    try:
        conn = socket.create_connection((host, port), timeout=timeout)
        conn.close()
    except (OSError, socket.timeout) as exc:
        raise GuardError(
            f"F6_EGRESS_PROXY is unreachable at {host}:{port}: {exc}",
            {"code": "proxy_unavailable", "host": host, "port": port},
        ) from exc

# ── F6 Spec 03: end proxy validation helpers ──────────────────────────────────


def decode_spec() -> dict:
    raw = os.environ.get("F6_RUN_SPEC_B64")
    if not raw:
        raise GuardError("F6_RUN_SPEC_B64 is missing.", {"field": "F6_RUN_SPEC_B64"})
    try:
        decoded = base64.b64decode(raw, validate=True)
        spec = json.loads(decoded.decode("utf-8"))
    except (base64.binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GuardError("F6_RUN_SPEC_B64 must contain strict base64-encoded UTF-8 JSON.") from exc
    if not isinstance(spec, dict):
        raise GuardError("Run spec must be a JSON object.")
    unknown = set(spec) - ALLOWED_FIELDS
    if unknown:
        raise GuardError("Run spec contains unknown fields.", {"unknown_fields": sorted(unknown)})

    if spec.get("schema") != 1:
        raise GuardError("Run spec schema must be 1.", {"field": "schema"})
    mode = spec.get("mode", "smoke")
    if mode not in MODES:
        raise GuardError(
            f"Unsupported mode {mode!r}; expected one of {sorted(MODES)}.",
            {"field": "mode"},
        )

    run_id = spec.get("run_id")
    if not isinstance(run_id, str):
        raise GuardError("run_id is required.", {"field": "run_id"})

    target = validate_url(spec.get("target_url"))

    # Mode-field matrix (Spec 07): smoke-only vs scenario-only fields.
    if mode == "scenario":
        bad = SMOKE_ONLY_FIELDS & set(spec)
        if bad:
            raise GuardError(
                f"Fields {sorted(bad)} are smoke-only.", {"field": sorted(bad)[0]})
        if "steps" not in spec:
            raise GuardError("scenario mode requires steps.", {"field": "steps"})
        steps = spec["steps"]
        if not isinstance(steps, list) or not 1 <= len(steps) <= 30:
            raise GuardError("steps must contain 1 through 30 entries.", {"field": "steps"})
        for i, step in enumerate(steps):
            if not isinstance(step, dict) or step.get("action") not in SCENARIO_ACTIONS:
                raise GuardError(
                    f"steps[{i}] has a missing or unknown action.",
                    {"field": f"steps[{i}].action"})
        allow_submit = spec.get("allow_submit", False)
        if not isinstance(allow_submit, bool):
            raise GuardError("allow_submit must be a boolean.", {"field": "allow_submit"})
    else:
        bad = SCENARIO_ONLY_FIELDS & set(spec)
        if bad:
            raise GuardError(
                f"Fields {sorted(bad)} require mode 'scenario'.",
                {"field": sorted(bad)[0]})
        depth = spec.get("crawl_depth")
        if depth not in (0, 1):
            raise GuardError("crawl_depth must be 0 or 1.", {"field": "crawl_depth"})

        max_pages = spec.get("max_pages", 10)
        if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not 1 <= max_pages <= 10:
            raise GuardError("max_pages must be an integer from 1 through 10.", {"field": "max_pages"})

    viewports = spec.get("viewports")
    if mode == "scenario":
        # Spec 07: non-empty subset of the two Spec 02 viewports.
        if viewports is None:
            viewports = [dict(VIEWPORTS[0])]
        elif (not isinstance(viewports, list) or not viewports
              or any(not isinstance(v, dict) or v.get("name") not in ("desktop", "mobile")
                     for v in viewports)):
            raise GuardError(
                "scenario viewports must be a non-empty subset of desktop/mobile.",
                {"field": "viewports"})
        else:
            names = [v["name"] for v in viewports]
            if len(set(names)) != len(names):
                raise GuardError("scenario viewports must not contain duplicates.",
                                 {"field": "viewports"})
            by_name = {v["name"]: dict(v) for v in VIEWPORTS}
            viewports = [by_name[n] for n in names]
    elif viewports is None:
        viewports = [dict(v) for v in VIEWPORTS]
    elif not isinstance(viewports, list) or viewports != [dict(v) for v in VIEWPORTS]:
        raise GuardError("viewports must be omitted or exactly the desktop/mobile Spec 02 viewports.", {"field": "viewports"})

    timeouts = spec.get("timeouts")
    if timeouts is None:
        timeouts = {"navigation_ms": 30000, "total_ms": 180000}
    if not isinstance(timeouts, dict) or set(timeouts) - {"navigation_ms", "total_ms"}:
        raise GuardError("timeouts contains unknown or invalid fields.", {"field": "timeouts"})
    navigation_ms = timeouts.get("navigation_ms", 30000)
    total_ms = timeouts.get("total_ms", 180000)
    if not isinstance(navigation_ms, int) or isinstance(navigation_ms, bool) or navigation_ms < 1:
        raise GuardError("navigation_ms must be a positive integer.", {"field": "timeouts.navigation_ms"})
    if not isinstance(total_ms, int) or isinstance(total_ms, bool) or total_ms < 1:
        raise GuardError("total_ms must be a positive integer.", {"field": "timeouts.total_ms"})
    navigation_ms = min(navigation_ms, 30000)
    total_ms = min(total_ms, 240000)

    user_agent = spec.get("user_agent", "ATDG-FrontendTester/1.0")
    if not isinstance(user_agent, str) or "\n" in user_agent or "\r" in user_agent:
        raise GuardError("user_agent must be a single-line string.", {"field": "user_agent"})

    out = {
        "schema": 1,
        "run_id": run_id,
        "mode": mode,
        "target_url": target["url"],
        "viewports": viewports,
        "timeouts": {"navigation_ms": navigation_ms, "total_ms": total_ms},
        "user_agent": user_agent,
    }
    if mode == "scenario":
        out["steps"] = spec["steps"]
        out["allow_submit"] = spec.get("allow_submit", False)
        step_timeout_ms = spec.get("step_timeout_ms")
        if step_timeout_ms is not None:
            if not isinstance(step_timeout_ms, int) or isinstance(step_timeout_ms, bool) \
                    or not 1000 <= step_timeout_ms <= 30000:
                raise GuardError(
                    "step_timeout_ms must be an integer from 1000 through 30000.",
                    {"field": "step_timeout_ms"})
            out["step_timeout_ms"] = step_timeout_ms
    else:
        out["crawl_depth"] = depth
        out["max_pages"] = max_pages
    return out


def main() -> int:
    out_dir = Path("/out")
    started = utc_now()

    try:
        spec = decode_spec()
    except GuardError as exc:
        print(str(exc), file=sys.stderr)
        write_result(out_dir, {
            "schema": 1,
            "mode": "unknown",
            "blocked": False,
            "error": result_error("invalid_run_spec", exc.message, exc.details),
            "started_at": started,
            "finished_at": utc_now(),
            "pages": [],
            "steps": [],
            "traces": {},
        })
        return 2

    # ── F6 Spec 03: proxy validation (FR-015, FR-016) ────────────────────────
    _raw_proxy = os.environ.get("F6_EGRESS_PROXY", "")
    proxy_config = None  # type: dict | None  # {"server": url} or None
    if _raw_proxy:
        try:
            _proxy_info = validate_proxy_config(_raw_proxy)
            check_proxy_reachability(_proxy_info["host"], _proxy_info["port"])
            proxy_config = {"server": _raw_proxy}
        except GuardError as exc:
            _code = exc.details.get("code", "proxy_unavailable")
            print(str(exc), file=sys.stderr)
            write_result(out_dir, {
                "schema": 1,
                "mode": "unknown",
                "blocked": False,
                "error": result_error(_code, exc.message, exc.details),
                "started_at": started,
                "finished_at": utc_now(),
                "pages": [],
                "steps": [],
                "traces": {},
            })
            return 2
    # ── F6 Spec 03: end proxy validation ─────────────────────────────────────

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                proxy=proxy_config,  # FR-017/FR-018: proxy={"server": url} or None
                args=[
                    "--disable-webrtc",
                    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
                    "--disable-features=WebRtcHideLocalIpsWithMdns",
                    "--disable-popup-blocking",
                ],
            )

            mode_result = MODES[spec["mode"]](browser, spec, out_dir)
            browser.close()
    except Exception as exc:
        write_result(out_dir, {
            "schema": 1,
            "mode": spec.get("mode", "unknown") if isinstance(spec, dict) else "unknown",
            "blocked": False,
            "error": result_error("runner_internal_error", "Runner failed unexpectedly.", {"exception": exc.__class__.__name__}),
            "started_at": started,
            "finished_at": utc_now(),
            "pages": [],
            "steps": [],
            "traces": {},
        })
        print(str(exc), file=sys.stderr)
        return 70

    root_error = mode_result.pop("root_error", None)
    blocked = mode_result.pop("blocked", False)
    run_mode = spec.get("mode", "smoke")

    if blocked:
        payload = {
            "schema": 1,
            "mode": run_mode,
            "blocked": True,
            "error": result_error("blocked_by_guard", "Browser navigation was blocked by the L2 guard."),
            "started_at": started,
            "finished_at": utc_now(),
            "pages": mode_result.get("pages") or [],
            "steps": mode_result.get("steps") or [],
            "traces": mode_result.get("traces") or {},
        }
        write_result(out_dir, payload)
        return 3

    if root_error:
        if root_error.get("code") == "runner_timeout":
            return_code = 124
        else:
            return_code = 4
        payload = {
            "schema": 1,
            "mode": run_mode,
            "blocked": False,
            "error": result_error(root_error["code"], root_error["message"], root_error.get("details")),
            "started_at": started,
            "finished_at": utc_now(),
            "pages": mode_result.get("pages") or [],
            "steps": mode_result.get("steps") or [],
            "traces": mode_result.get("traces") or {},
        }
        write_result(out_dir, payload)
        return return_code

    payload = {
        "schema": 1,
        "mode": run_mode,
        "blocked": False,
        "error": None,
        "started_at": started,
        "finished_at": utc_now(),
        "pages": mode_result.get("pages") or [],
        "steps": mode_result.get("steps") or [],
        "traces": mode_result.get("traces") or {},
    }
    if not write_result(out_dir, payload):
        print("Unable to write /out/result.json", file=sys.stderr)
        return 70
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
