"""
F6 secrets service (Spec 07).

Fernet-encrypted secret storage in ``frontend_secrets`` via
``frontend_secret_repo``. Plaintext exists only in memory between
``resolve_for_run`` and container dispatch; ``${secret:NAME}`` references
are the only form that travels through run docs, Celery messages, and the
run spec.
"""

import base64
import io
import json
import logging
import re
import zipfile
from datetime import datetime, timedelta
from typing import Dict, Iterable, Optional

from django.conf import settings

from core_ai.repository.frontend_secret_repo import get_secret_repo

logger = logging.getLogger(__name__)

SUBSTITUTE_RE = re.compile(r"\$\{secret:([A-Z][A-Z0-9_]{0,63})\}")
SECRET_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")

MASK = "***"


def _fernet():
    """Build a Fernet instance from settings.F6_SECRETS_KEY.

    Raises RuntimeError when the key is missing/invalid (fail closed).
    """
    from cryptography.fernet import Fernet

    key = getattr(settings, "F6_SECRETS_KEY", "") or ""
    key = key.strip()
    if not key:
        raise RuntimeError("F6_SECRETS_KEY is not configured")
    try:
        return Fernet(key.encode("ascii"))
    except Exception as exc:
        raise RuntimeError("F6_SECRETS_KEY is not a valid Fernet key") from exc


def _ttl_seconds() -> int:
    try:
        value = int(getattr(settings, "F6_SECRETS_TTL_SECONDS", 3600))
    except (TypeError, ValueError):
        value = 3600
    return value if value > 0 else 3600


def encrypt_secrets(secrets: Dict[str, str]) -> Dict[str, str]:
    """Encrypt a name→value map. Returns name→Fernet-token map."""
    if not secrets:
        return {}
    f = _fernet()
    return {name: f.encrypt(value.encode("utf-8")).decode("ascii")
            for name, value in secrets.items()}


def decrypt_secrets(enc_secrets: Dict[str, str]) -> Dict[str, str]:
    """Decrypt a name→token map back to plaintext."""
    if not enc_secrets:
        return {}
    f = _fernet()
    out = {}
    for name, token in enc_secrets.items():
        try:
            out[name] = f.decrypt(token.encode("ascii")).decode("utf-8")
        except Exception as exc:
            logger.error("[F6] Failed to decrypt secret %s: %s", name, exc)
            raise RuntimeError(f"Failed to decrypt secret {name}") from exc
    return out


def store_for_run(run_id: str, user_id: str, secrets: Dict[str, str]) -> None:
    """Encrypt and persist secrets for a run (upsert)."""
    if not secrets:
        return
    enc = encrypt_secrets(secrets)
    expires_at = datetime.utcnow() + timedelta(seconds=_ttl_seconds())
    get_secret_repo().put(run_id, user_id, enc, expires_at)


def resolve_for_run(run_id: str) -> Dict[str, str]:
    """Load + decrypt secrets for a run. Returns {} when none exist."""
    doc = get_secret_repo().get_for_run(run_id)
    if not doc:
        return {}
    return decrypt_secrets(doc.get("secrets") or {})


def delete_for_run(run_id: str) -> None:
    """Delete the secrets doc for a run (best-effort, idempotent)."""
    try:
        get_secret_repo().delete(run_id)
    except Exception as exc:
        logger.warning("[F6] secrets.delete_for_run(%s) failed: %s", run_id, exc)


def has_secret_refs(value) -> bool:
    """True if a string contains at least one ${secret:NAME} reference."""
    return isinstance(value, str) and bool(SUBSTITUTE_RE.search(value))


def substitute_refs(text: str, secrets: Dict[str, str]) -> str:
    """Replace ${secret:NAME} refs with plaintext values.

    Unknown refs are left untouched so the runner can report them.
    """
    if not isinstance(text, str) or "${secret:" not in text:
        return text
    def _rep(match):
        return secrets.get(match.group(1), match.group(0))
    return SUBSTITUTE_RE.sub(_rep, text)


def _secret_values(secrets: Dict[str, str]) -> Iterable[str]:
    """Yield plaintext values worth redacting (non-trivial length only)."""
    for value in (secrets or {}).values():
        if isinstance(value, str) and len(value) >= 4:
            yield value


def redact_text(text: str, secrets: Dict[str, str]) -> str:
    """Replace every occurrence of a secret value in text with ``***``."""
    if not text or not secrets:
        return text
    for value in _secret_values(secrets):
        if value in text:
            text = text.replace(value, MASK)
    return text


def redact_json_strings(obj, secrets: Dict[str, str]):
    """Recursively redact secret values inside a JSON-able structure."""
    if not secrets:
        return obj
    if isinstance(obj, str):
        return redact_text(obj, secrets)
    if isinstance(obj, list):
        return [redact_json_strings(v, secrets) for v in obj]
    if isinstance(obj, dict):
        return {k: redact_json_strings(v, secrets) for k, v in obj.items()}
    return obj


def redact_zip_bytes(data: bytes, secrets: Dict[str, str]) -> bytes:
    """Rewrite a zip archive redacting secret values in every entry.

    Replacement is byte-level (UTF-8 encoded secret → ``***``) so binary
    entries — e.g. captured POST bodies — are covered too, not just text.
    Returns the original bytes unchanged when there is nothing to redact
    or the archive cannot be parsed. Bounded by callers (trace cap 20 MiB).
    """
    if not data or not secrets:
        return data
    values = [v.encode("utf-8") for v in _secret_values(secrets)]
    if not values:
        return data
    mask = MASK.encode("utf-8")
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        out_buf = io.BytesIO()
        changed = False
        with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                content = src.read(info.filename)
                payload = content
                for v in values:
                    if v in payload:
                        payload = payload.replace(v, mask)
                        changed = True
                dst.writestr(info, payload)
        src.close()
        return out_buf.getvalue() if changed else data
    except Exception as exc:
        logger.warning("[F6] redact_zip_bytes failed (keeping original): %s", exc)
        return data


def secrets_b64(secrets: Dict[str, str]) -> str:
    """Encode a plaintext secret map for the F6_SECRETS_B64 container env."""
    return base64.b64encode(
        json.dumps(secrets, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")


def parse_secrets_b64(raw: Optional[str]) -> Dict[str, str]:
    """Decode F6_SECRETS_B64 (runner side). Returns {} on any failure."""
    if not raw:
        return {}
    try:
        data = json.loads(base64.b64decode(raw, validate=True).decode("utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items()}
