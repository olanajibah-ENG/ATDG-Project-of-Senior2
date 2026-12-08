"""
F6 internal page-context pack (Spec 08 — AI Scenario Assist).

Optional, bounded, text-only metadata extracted from the target page so
the assist prompt has *some* grounding. Strictly internal: the pack is
never returned to the client, never persisted, never logged.

Rules (charter §7 Phase 3 Errata + spec OQ-2):
- L1 ``validate_target_url`` gate before any fetch (public http/https
  :80/:443, no private/metadata IPs).
- Single GET, capped bytes, ``text/html`` only.
- Extracts visible text + structural hints (title, headings, link texts,
  form field label/type/required). NEVER collects ``value`` attributes,
  scripts, or styles; NEVER uses ``evaluate``.
- Best-effort: any failure returns ``(None, warning)`` — the suggestion
  proceeds without context.
"""

import logging
import re
from html.parser import HTMLParser
from typing import Optional, Tuple

import requests

from .url_validator import validate_target_url

logger = logging.getLogger(__name__)

DEFAULT_FETCH_TIMEOUT = 10
DEFAULT_MAX_BYTES = 512 * 1024
DEFAULT_MAX_CHARS = 16000
_USER_AGENT = "ATDG-F6-Context/1.0"

_WS_RE = re.compile(r"\s+")


class _PageParser(HTMLParser):
    """Collects text-only structural hints; skips script/style/noscript."""

    _SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts = []
        self.headings = []
        self.links = []
        self.fields = []
        # form-field metadata collection state
        self._in_title = False
        self._skip_depth = 0
        self._capture = None      # ("heading", level) | ("link",) | ("label",)
        self._capture_parts = []
        self._form_labels = {}    # id/name -> label text (best effort)
        self._pending_input = None  # input tag attrs awaiting a label

    # -- helpers ---------------------------------------------------------
    def _text(self, parts) -> str:
        return _WS_RE.sub(" ", " ".join(parts)).strip()

    def _flush_capture(self):
        if self._capture is None:
            return
        kind = self._capture[0]
        text = self._text(self._capture_parts)
        if text:
            if kind == "heading":
                self.headings.append(text[:200])
            elif kind == "link":
                self.links.append(text[:200])
            elif kind == "label":
                self._form_labels[self._capture[1]] = text[:200]
        self._capture = None
        self._capture_parts = []

    # -- parser events ----------------------------------------------------
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        tag = tag.lower()
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = True
        elif tag in ("h1", "h2", "h3"):
            self._flush_capture()
            self._capture = ("heading", int(tag[1]))
            self._capture_parts = []
        elif tag == "a":
            self._flush_capture()
            self._capture = ("link",)
            self._capture_parts = []
        elif tag == "label":
            for key in ("for", "id", "name"):
                if attrs.get(key):
                    self._flush_capture()
                    self._capture = ("label", attrs[key])
                    self._capture_parts = []
                    break
        elif tag in ("input", "select", "textarea"):
            # Metadata only: type + required + associated label. NEVER the
            # value attribute.
            ftype = (attrs.get("type") or "text").lower()
            if ftype in ("hidden", "submit", "button", "image", "reset"):
                return
            name = attrs.get("name") or attrs.get("id") or ""
            label = ""
            for key in (attrs.get("id"), attrs.get("name")):
                if key and key in self._form_labels:
                    label = self._form_labels[key]
                    break
            entry = f"{ftype}" + (f" required" if attrs.get("required") is not None else "")
            if label:
                entry += f' "{label[:120]}"'
            if name:
                entry += f" name={name[:80]}"
            self.fields.append(entry[:300])

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self._SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = False
        elif tag in ("h1", "h2", "h3", "a", "label"):
            self._flush_capture()

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
        if self._capture is not None:
            self._capture_parts.append(data)


def _extract_pack(html: str, max_chars: int) -> str:
    parser = _PageParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        # Malformed HTML still yields whatever was collected.
        pass

    lines = []
    title = _WS_RE.sub(" ", " ".join(parser.title_parts)).strip()
    if title:
        lines.append(f"title: {title[:200]}")
    if parser.headings:
        lines.append("headings: " + " | ".join(parser.headings[:10]))
    if parser.fields:
        lines.append("form fields: " + "; ".join(parser.fields[:25]))
    if parser.links:
        lines.append("links: " + " | ".join(parser.links[:30]))
    pack = "\n".join(lines)
    return pack[:max_chars]


def collect(target_url: str, *, fetch_timeout: Optional[int] = None,
            max_bytes: Optional[int] = None,
            max_chars: Optional[int] = None) -> Tuple[Optional[str], Optional[str]]:
    """Fetch + extract a bounded text-only context pack.

    Returns ``(pack_text, None)`` on success or ``(None, warning_code)``
    on any failure — context is best-effort enrichment, never fatal.
    """
    from django.conf import settings

    timeout = fetch_timeout or int(getattr(
        settings, "F6_AI_FETCH_TIMEOUT_SECONDS", DEFAULT_FETCH_TIMEOUT))
    byte_cap = max_bytes or int(getattr(
        settings, "F6_AI_MAX_CONTEXT_BYTES", DEFAULT_MAX_BYTES))
    char_cap = max_chars or int(getattr(
        settings, "F6_AI_CONTEXT_MAX_CHARS", DEFAULT_MAX_CHARS))

    try:
        validate_target_url(target_url)
    except Exception:
        return None, "invalid_target_url"

    try:
        resp = requests.get(
            target_url,
            timeout=timeout,
            headers={"User-Agent": _USER_AGENT, "Accept": "text/html"},
            allow_redirects=True,
            stream=True,
        )
    except Exception as exc:
        logger.info("[F6] ai context fetch failed for %s: %s",
                    target_url, exc.__class__.__name__)
        return None, "fetch_failed"

    try:
        if resp.status_code != 200:
            return None, "fetch_failed"
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "html" not in ctype:
            return None, "not_html"
        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total >= byte_cap:
                break
        html = b"".join(chunks)[:byte_cap].decode("utf-8", errors="replace")
    except Exception as exc:
        logger.info("[F6] ai context read failed for %s: %s",
                    target_url, exc.__class__.__name__)
        return None, "fetch_failed"
    finally:
        resp.close()

    pack = _extract_pack(html, char_cap)
    if not pack:
        return None, "empty_context"
    return pack, None
