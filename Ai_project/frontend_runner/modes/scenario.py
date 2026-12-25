"""F6 scenario mode — deterministic user-defined steps (Spec 07).

Executes ``spec["steps"]`` once per configured viewport. Secrets arrive via
the ``F6_SECRETS_B64`` container env (base64 JSON name→value) and are only
ever substituted into ``fill.value`` / ``select.option`` fields. Secret
values are redacted from step messages before they reach result.json; the
worker additionally redacts trace zip bytes before artifact storage.
"""

import base64
import json
import os
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

try:
    from ..guard import GuardError, validate_redirect_url, validate_url
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from guard import GuardError, validate_redirect_url, validate_url

SECRET_REF_PREFIX = "${secret:"
MASK = "***"
_SUBMIT_JS = """el => {
    const t = (el.getAttribute('type') || '').toLowerCase();
    if (t === 'submit') return true;
    if (el.tagName === 'BUTTON' && !el.hasAttribute('type')) {
        return !!el.closest('form');
    }
    return false;
}"""
_FORM_JS = "el => !!el.closest('form')"


def _step_timeout_ms(spec: dict) -> int:
    value = spec.get("step_timeout_ms")
    if isinstance(value, int) and not isinstance(value, bool):
        return min(max(value, 1000), 30000)
    try:
        value = int(os.environ.get("F6_SCENARIO_STEP_TIMEOUT_MS", "10000"))
    except (TypeError, ValueError):
        value = 10000
    return min(max(value, 1000), 30000)


def _load_secrets() -> dict:
    """Decode F6_SECRETS_B64 → {NAME: plaintext}. Never logged."""
    raw = os.environ.get("F6_SECRETS_B64", "")
    if not raw:
        return {}
    try:
        data = json.loads(base64.b64decode(raw, validate=True).decode("utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _redact(text, secrets: dict) -> str:
    if not isinstance(text, str) or not text:
        return text
    for value in (secrets or {}).values():
        if isinstance(value, str) and len(value) >= 4 and value in text:
            text = text.replace(value, MASK)
    return text


def _resolve_secret(value, secrets: dict):
    """Return (resolved_value, missing_name_or_None) for fill/select."""
    if isinstance(value, str) and value.startswith(SECRET_REF_PREFIX) \
            and value.endswith("}"):
        name = value[len(SECRET_REF_PREFIX):-1]
        if name in secrets:
            return secrets[name], None
        return None, name
    return value, None


def _locator_for(page, target: dict):
    if "role" in target:
        return page.get_by_role(target["role"], name=target.get("name"))
    if "label" in target:
        return page.get_by_label(target["label"])
    if "text" in target:
        return page.get_by_text(target["text"])
    if "test_id" in target:
        return page.get_by_test_id(target["test_id"])
    if "css" in target:
        return page.locator(target["css"])
    raise GuardError("Step target has no recognized selector.", {"field": "target"})


def _is_submit_element(locator) -> bool:
    try:
        return bool(locator.evaluate(_SUBMIT_JS))
    except Exception:
        return False


def _safe_slug(url: str) -> str:
    parsed = urlparse(url)
    slug = "".join(
        ch if ch.isalnum() or ch in "-_" else "-"
        for ch in parsed.path.strip("/")
    ).strip("-")
    return slug[:50] or "home"


def _step(index, viewport, action, status, duration_ms, message=None,
          screenshot=None):
    entry = {
        "index": index,
        "viewport": viewport,
        "action": action,
        "status": status,
        "duration_ms": int(duration_ms),
        "message": message,
    }
    if screenshot:
        entry["screenshot"] = screenshot
    return entry


def _capture(out_dir, rel: str, page, full_page=False):
    try:
        (out_dir / "screenshots").mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out_dir / rel), full_page=full_page)
        return rel
    except Exception:
        return None


class _StepFailed(Exception):
    """A scenario step assertion/action failed (not a guard violation)."""


def run_scenario(browser, spec: dict, out_dir) -> dict:
    """Execute scenario steps per viewport; return result payload fields."""
    root = spec["target_url"]
    steps_spec = spec.get("steps") or []
    allow_submit = bool(spec.get("allow_submit"))
    navigation_ms = spec["timeouts"]["navigation_ms"]
    total_budget_s = spec["timeouts"]["total_ms"] / 1000
    step_timeout_ms = _step_timeout_ms(spec)
    root_origin = f"{urlparse(root).scheme}://{urlparse(root).netloc}".rstrip("/")
    secrets = _load_secrets()

    steps_out = []
    traces = {}
    blocked = False
    root_error = None
    runner_started = time.monotonic()

    for viewport in spec["viewports"]:
        name = viewport["name"]
        context = browser.new_context(
            viewport={"width": viewport["width"], "height": viewport["height"]},
            accept_downloads=False,
            user_agent=spec["user_agent"],
        )

        def abort_download(route, request):
            nonlocal blocked
            try:
                validate_redirect_url(request.url)
            except GuardError:
                # Only document navigations flag the run as blocked; a
                # subresource/beacon with an over-long or odd URL is aborted
                # silently so third-party analytics cannot sink the run.
                if request.resource_type == "document":
                    blocked = True
                route.abort("blockedbyclient")
                return
            if request.resource_type in ("media", "other"):
                route.abort()
            else:
                route.continue_()

        context.route("**/*", abort_download)
        trace_path = out_dir / f"trace-{name}.zip"
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
        page = context.new_page()
        submit_state = {"count": 0}
        failed = False

        for index, step in enumerate(steps_spec):
            action = step.get("action")
            if failed or blocked:
                steps_out.append(_step(index, name, action, "skipped", 0,
                                       "Skipped after earlier failure."))
                continue
            elapsed = time.monotonic() - runner_started
            if elapsed >= total_budget_s:
                root_error = {"code": "runner_timeout",
                              "message": f"The runner reached its {int(total_budget_s)}-second total timeout."}
                steps_out.append(_step(index, name, action, "skipped", 0,
                                       "Skipped: run budget exhausted."))
                failed = True
                continue

            started = time.monotonic()
            message = None
            screenshot = None
            status = "passed"

            try:
                shot = _execute_step(
                    page, step, secrets, root, root_origin, out_dir,
                    navigation_ms, step_timeout_ms, allow_submit,
                    submit_state, name)
                if shot:
                    screenshot = shot
            except _StepFailed as exc:
                status = "failed"
                message = _redact(str(exc), secrets)[:500]
                screenshot = _capture(
                    out_dir, f"screenshots/step-{index}-fail-{name}.png",
                    page)
                failed = True
                # First-step goto failure = unreachable root (exit 4 path).
                if index == 0 and action == "goto":
                    root_error = {"code": "root_unreachable",
                                  "message": "The initial goto could not load the target.",
                                  "details": {"step_message": message}}
            except GuardError as exc:
                status = "failed"
                message = _redact(exc.message, secrets)[:500]
                blocked = True
                screenshot = _capture(
                    out_dir, f"screenshots/step-{index}-fail-{name}.png",
                    page)
                failed = True
                if index == 0 and action == "goto":
                    root_error = {"code": "blocked_by_guard",
                                  "message": str(exc), "details": exc.details}
            except Exception as exc:
                status = "failed"
                message = _redact(f"{exc.__class__.__name__}: {exc}", secrets)[:500]
                screenshot = _capture(
                    out_dir, f"screenshots/step-{index}-fail-{name}.png",
                    page)
                failed = True
                if index == 0 and action == "goto":
                    root_error = {"code": "root_unreachable",
                                  "message": "The initial goto could not load the target.",
                                  "details": {"exception": exc.__class__.__name__}}

            duration_ms = (time.monotonic() - started) * 1000
            steps_out.append(_step(index, name, action, status,
                                   duration_ms, message, screenshot))

        context.tracing.stop(path=str(trace_path))
        traces[name] = trace_path.name
        context.close()

    return {"pages": [], "steps": steps_out, "traces": traces,
            "blocked": blocked, "root_error": root_error}


def _execute_step(page, step, secrets, root, root_origin, out_dir,
                  navigation_ms, step_timeout_ms, allow_submit,
                  submit_state, viewport_name=""):
    """Run one step. Returns a screenshot rel-path for `screenshot` steps."""
    action = step["action"]

    if action == "goto":
        raw = step.get("url") or ""
        current = page.url or ""
        # Before the first navigation page.url is "about:blank" — resolve
        # relative URLs against the run's target_url instead.
        base = current if urlparse(current).scheme in ("http", "https") else root
        url = urljoin(base, raw)
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise _StepFailed("goto url scheme not allowed.")
        origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        if origin != root_origin:
            raise _StepFailed("goto must stay on the same origin as target_url.")
        validated = validate_url(url)
        response = page.goto(validated["url"], wait_until="load",
                             timeout=navigation_ms)
        if response is None:
            raise _StepFailed("goto returned no response.")
        return None

    locator = None
    if step.get("target") is not None:
        locator = _locator_for(page, step["target"])

    if action == "click":
        if locator is None:
            raise _StepFailed("click requires target.")
        if _is_submit_element(locator):
            _count_submit(allow_submit, submit_state)
        locator.click(timeout=step_timeout_ms)
    elif action == "fill":
        if locator is None:
            raise _StepFailed("fill requires target.")
        value, missing = _resolve_secret(step.get("value"), secrets)
        if missing is not None:
            raise _StepFailed(f"Secret {missing} is not defined for this run.")
        locator.fill(str(value), timeout=step_timeout_ms)
    elif action == "select":
        if locator is None:
            raise _StepFailed("select requires target.")
        option, missing = _resolve_secret(step.get("option"), secrets)
        if missing is not None:
            raise _StepFailed(f"Secret {missing} is not defined for this run.")
        try:
            locator.select_option(value=str(option), timeout=step_timeout_ms)
        except Exception:
            locator.select_option(label=str(option), timeout=step_timeout_ms)
    elif action == "check":
        if locator is None:
            raise _StepFailed("check requires target.")
        if step.get("checked", True):
            locator.check(timeout=step_timeout_ms)
        else:
            locator.uncheck(timeout=step_timeout_ms)
    elif action == "press":
        key = step.get("key")
        if not key:
            raise _StepFailed("press requires key.")
        if key in ("Enter", "Return") and locator is not None:
            try:
                in_form = locator.evaluate(_FORM_JS)
            except Exception:
                in_form = False
            if in_form:
                _count_submit(allow_submit, submit_state)
        if locator is not None:
            locator.press(key, timeout=step_timeout_ms)
        else:
            page.keyboard.press(key)
    elif action == "wait_for":
        if locator is None:
            raise _StepFailed("wait_for requires target.")
        timeout = min(int(step.get("timeout_ms") or step_timeout_ms),
                      step_timeout_ms)
        locator.wait_for(state=step.get("state", "visible"), timeout=timeout)
    elif action == "expect_visible":
        if locator is None:
            raise _StepFailed("expect_visible requires target.")
        locator.wait_for(state="visible", timeout=step_timeout_ms)
    elif action == "expect_text":
        text = step.get("text") or ""
        if locator is not None:
            actual = locator.inner_text(timeout=step_timeout_ms)
        else:
            actual = page.locator("body").inner_text(timeout=step_timeout_ms)
        ok = (text in actual) if step.get("contains") \
            else (actual.strip() == text.strip())
        if not ok:
            raise _StepFailed(
                "expect_text did not match page text. "
                f"Expected {'substring' if step.get('contains') else 'exact'} "
                f"{text[:80]!r}; got {actual[:160]!r}")
    elif action == "expect_url":
        current = page.url or ""
        if "contains" in step:
            ok = step["contains"] in current
        else:
            ok = current.rstrip("/") == str(step["equals"]).rstrip("/")
        if not ok:
            raise _StepFailed(
                f"expect_url failed: current URL is {current[:200]}")
    elif action == "screenshot":
        raw_name = "".join(ch if ch.isalnum() or ch in "-_" else "-"
                           for ch in (step.get("name") or "shot"))[:64] or "shot"
        vp = f"-{viewport_name}" if viewport_name else ""
        rel = f"screenshots/{raw_name}{vp}_{_safe_slug(page.url or root)}.png"
        return _capture(out_dir, rel, page, full_page=False)
    else:
        raise _StepFailed(f"Unknown action {action!r}.")
    return None


def _count_submit(allow_submit, submit_state):
    if not allow_submit:
        raise _StepFailed("submit_not_allowed: allow_submit is false.")
    submit_state["count"] += 1
    if submit_state["count"] > 1:
        raise _StepFailed("submit_limit: at most one submit per run.")
