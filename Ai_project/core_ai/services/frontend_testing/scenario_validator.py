"""
F6 scenario step validator (Spec 07).

Pure-function validation/sanitization for ``mode: "scenario"`` requests.
No I/O, no Django/DRF imports — unit-testable in isolation.
"""

import re
from typing import Dict, List, Optional, Tuple

ACTIONS = frozenset({
    "goto", "click", "fill", "select", "check", "press", "wait_for",
    "expect_visible", "expect_text", "expect_url", "screenshot",
})

SECRET_REF_RE = re.compile(r"^\$\{secret:([A-Z][A-Z0-9_]{0,63})\}$")
SECRET_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")

MAX_STEPS_DEFAULT = 30
MAX_SECRETS_PER_RUN = 20
MAX_SECRET_VALUE_CHARS = 1024
MAX_SECRETS_TOTAL_CHARS = 16 * 1024
MAX_STEP_STRING = 2048
MAX_NAME_STRING = 500
MAX_KEY_STRING = 64
MAX_SCREENSHOT_NAME = 64

# Fields allowed per action (beyond "action" itself).
ACTION_FIELDS = {
    "goto": {"url"},
    "click": {"target"},
    "fill": {"target", "value"},
    "select": {"target", "option"},
    "check": {"target", "checked"},
    "press": {"key", "target"},
    "wait_for": {"target", "state", "timeout_ms"},
    "expect_visible": {"target"},
    "expect_text": {"target", "text", "contains"},
    "expect_url": {"contains", "equals"},
    "screenshot": {"name"},
}

TARGET_KEYS = ("role", "label", "text", "test_id", "css")
TARGET_ALLOWED_KEYS = TARGET_KEYS + ("name",)  # "name" only valid with "role"
WAIT_STATES = frozenset({"visible", "hidden", "attached"})

# Mode-field matrix (contract §2).
SCENARIO_ONLY_FIELDS = frozenset({"steps", "secrets", "allow_submit"})
SMOKE_ONLY_FIELDS = frozenset({"crawl_depth", "max_pages"})
SHARED_FIELDS = frozenset({
    "target_url", "mode", "viewports", "ownership_confirmed",
    "timeouts", "user_agent",
})


def _err(field: str, message: str) -> Dict:
    return {"field": field, "message": message}


def _is_secret_ref(value) -> Optional[str]:
    """Return the secret NAME if value is exactly ``${secret:NAME}``."""
    if not isinstance(value, str):
        return None
    m = SECRET_REF_RE.match(value)
    return m.group(1) if m else None


def validate_secrets(raw_secrets, max_per_run: int = MAX_SECRETS_PER_RUN) -> Tuple[Optional[Dict], Optional[Dict]]:
    """Validate the ``secrets`` request map.

    Returns ``(normalized_dict, None)`` or ``(None, error_dict)``.
    """
    if raw_secrets is None:
        return {}, None
    if not isinstance(raw_secrets, dict):
        return None, _err("secrets", "secrets must be an object mapping names to values.")
    if len(raw_secrets) > max_per_run:
        return None, _err("secrets", f"At most {max_per_run} secrets per run.")
    normalized = {}
    total = 0
    for name, value in raw_secrets.items():
        if not isinstance(name, str) or not SECRET_NAME_RE.match(name):
            return None, _err(
                "secrets",
                "Secret names must match ^[A-Z][A-Z0-9_]{0,63}$.",
            )
        if not isinstance(value, str) or not value:
            return None, _err("secrets", f"Secret {name} must be a non-empty string.")
        if len(value) > MAX_SECRET_VALUE_CHARS:
            return None, _err(
                "secrets",
                f"Secret {name} exceeds {MAX_SECRET_VALUE_CHARS} characters.",
            )
        total += len(value)
        normalized[name] = value
    if total > MAX_SECRETS_TOTAL_CHARS:
        return None, _err(
            "secrets",
            f"Secrets total exceeds {MAX_SECRETS_TOTAL_CHARS} characters.",
        )
    return normalized, None


def _validate_target(target) -> Optional[Dict]:
    """Validate a step ``target`` selector. Returns error or None."""
    if not isinstance(target, dict):
        return _err("target", "target must be an object.")
    present = [k for k in TARGET_KEYS if k in target]
    extra = set(target) - set(TARGET_ALLOWED_KEYS)
    if extra:
        return _err("target", f"Unknown target keys: {sorted(extra)}.")
    if "name" in target and "role" not in target:
        return _err("target", "target.name is only valid together with target.role.")
    if "name" in target and (not isinstance(target["name"], str)
                             or not target["name"].strip()
                             or len(target["name"]) > MAX_NAME_STRING):
        return _err("target", "target.name must be a non-empty string ≤500 chars.")
    if len(present) != 1:
        return _err("target", "target must contain exactly one selector key.")
    key = present[0]
    value = target[key]
    if not isinstance(value, str) or not value.strip():
        return _err("target", f"target.{key} must be a non-empty string.")
    if len(value) > MAX_NAME_STRING:
        return _err("target", f"target.{key} exceeds {MAX_NAME_STRING} characters.")
    if "\x00" in value or "\n" in value or "\r" in value:
        return _err("target", f"target.{key} must be a single-line string.")
    if "${secret:" in value:
        return _err(
            "target",
            f"target.{key} may not contain secret references.")
    return None


def _validate_str(value, field: str, max_len: int = MAX_STEP_STRING) -> Optional[Dict]:
    if not isinstance(value, str):
        return _err(field, f"{field} must be a string.")
    if len(value) > max_len:
        return _err(field, f"{field} exceeds {max_len} characters.")
    if "\x00" in value:
        return _err(field, f"{field} must not contain NUL bytes.")
    if "${secret:" in value:
        return _err(
            field,
            f"{field} may not contain secret references; "
            "${secret:NAME} is only allowed in fill.value and select.option.")
    return None


def validate_steps(raw_steps, secret_names=None,
                   max_steps: int = MAX_STEPS_DEFAULT) -> Tuple[Optional[List[Dict]], Optional[Dict]]:
    """Validate and normalize a scenario ``steps`` array.

    ``secret_names``: iterable of allowed secret names (from the request's
    ``secrets`` map). Secret references are permitted only in
    ``fill.value`` and ``select.option``.

    Returns ``(normalized_steps, None)`` or ``(None, error_dict)``.
    """
    if not isinstance(raw_steps, list):
        return None, _err("steps", "steps must be an array.")
    if not raw_steps:
        return None, _err("steps", "steps must contain at least one step.")
    if len(raw_steps) > max_steps:
        return None, _err("steps", f"At most {max_steps} steps per run.")

    allowed_secret_names = set(secret_names or [])
    normalized = []
    for idx, step in enumerate(raw_steps):
        prefix = f"steps[{idx}]"
        if not isinstance(step, dict):
            return None, _err(prefix, "Each step must be an object.")
        action = step.get("action")
        if action not in ACTIONS:
            return None, _err(
                f"{prefix}.action",
                f"Unknown action {action!r}. Allowed: {sorted(ACTIONS)}.",
            )
        extra = set(step) - ACTION_FIELDS[action] - {"action"}
        if extra:
            return None, _err(
                f"{prefix}", f"Unknown fields for {action}: {sorted(extra)}.")

        entry = {"action": action}
        fields = ACTION_FIELDS[action]

        if "url" in fields:
            err = _validate_str(step.get("url"), f"{prefix}.url")
            if err:
                return None, err
            if step.get("url") is None:
                return None, _err(f"{prefix}.url", "goto requires url.")
            entry["url"] = step["url"]

        if "target" in fields:
            target = step.get("target")
            if target is None:
                # press (keyboard-only) and expect_text (whole-page) may omit target
                if action not in ("press", "expect_text"):
                    return None, _err(f"{prefix}.target", f"{action} requires target.")
            else:
                err = _validate_target(target)
                if err:
                    err["field"] = f"{prefix}.{err['field']}"
                    return None, err
                # role+name composite is stored as {"role": ..., "name": ...}
                entry["target"] = dict(target)

        if action == "fill":
            value = step.get("value")
            if value is None:
                return None, _err(f"{prefix}.value", "fill requires value.")
            secret_name = _is_secret_ref(value)
            if secret_name is not None:
                if secret_name not in allowed_secret_names:
                    return None, _err(
                        f"{prefix}.value",
                        f"Secret reference {secret_name} is not defined in secrets.")
                entry["value"] = value
            else:
                err = _validate_str(value, f"{prefix}.value")
                if err:
                    return None, err
                entry["value"] = value

        if action == "select":
            option = step.get("option")
            if option is None:
                return None, _err(f"{prefix}.option", "select requires option.")
            secret_name = _is_secret_ref(option)
            if secret_name is not None:
                if secret_name not in allowed_secret_names:
                    return None, _err(
                        f"{prefix}.option",
                        f"Secret reference {secret_name} is not defined in secrets.")
                entry["option"] = option
            else:
                err = _validate_str(option, f"{prefix}.option")
                if err:
                    return None, err
                entry["option"] = option

        if action == "press":
            key = step.get("key")
            if not isinstance(key, str) or not key or len(key) > MAX_KEY_STRING:
                return None, _err(f"{prefix}.key", "press requires key (1-64 chars).")
            if "\x00" in key or "\n" in key or "\r" in key:
                return None, _err(f"{prefix}.key", "key must be single-line.")
            if "${secret:" in key:
                return None, _err(
                    f"{prefix}.key",
                    "key may not contain secret references.")
            entry["key"] = key

        if action == "check":
            checked = step.get("checked", True)
            if not isinstance(checked, bool):
                return None, _err(f"{prefix}.checked", "checked must be a boolean.")
            entry["checked"] = checked

        if action == "wait_for":
            state = step.get("state", "visible")
            if state not in WAIT_STATES:
                return None, _err(f"{prefix}.state", f"state must be one of {sorted(WAIT_STATES)}.")
            entry["state"] = state
            timeout_ms = step.get("timeout_ms")
            if timeout_ms is not None:
                if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or timeout_ms < 1:
                    return None, _err(f"{prefix}.timeout_ms", "timeout_ms must be a positive integer.")
                entry["timeout_ms"] = timeout_ms

        if action == "expect_text":
            if "text" not in step:
                return None, _err(f"{prefix}.text", "expect_text requires text.")
            err = _validate_str(step["text"], f"{prefix}.text")
            if err:
                return None, err
            entry["text"] = step["text"]
            contains = step.get("contains", False)
            if not isinstance(contains, bool):
                return None, _err(f"{prefix}.contains", "contains must be a boolean.")
            entry["contains"] = contains

        if action == "expect_url":
            has_contains = "contains" in step
            has_equals = "equals" in step
            if has_contains == has_equals:
                return None, _err(f"{prefix}", "expect_url requires exactly one of contains/equals.")
            key = "contains" if has_contains else "equals"
            err = _validate_str(step[key], f"{prefix}.{key}")
            if err:
                return None, err
            entry[key] = step[key]

        if action == "screenshot":
            name = step.get("name")
            if not isinstance(name, str) or not name.strip():
                return None, _err(f"{prefix}.name", "screenshot requires name.")
            if len(name) > MAX_SCREENSHOT_NAME or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                return None, _err(
                    f"{prefix}.name",
                    "screenshot name must match [A-Za-z0-9_-]{1,64}.")
            entry["name"] = name

        normalized.append(entry)
    return normalized, None


def validate_mode_fields(mode: str, present_fields) -> Optional[Dict]:
    """Enforce the mode-field matrix. Returns error dict or None."""
    present = set(present_fields)
    if mode == "scenario":
        bad = (present & SMOKE_ONLY_FIELDS)
        if bad:
            return _err(
                sorted(bad)[0],
                f"Field(s) {sorted(bad)} are smoke-only and not allowed with mode 'scenario'.")
    else:  # smoke
        bad = present & SCENARIO_ONLY_FIELDS
        if bad:
            return _err(
                sorted(bad)[0],
                f"Field(s) {sorted(bad)} are scenario-only and require mode 'scenario'.")
    return None
