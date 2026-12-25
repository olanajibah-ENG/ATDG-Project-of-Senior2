"""
F6 artifact storage — Spec 05.

Persists runner ``/out`` artifacts (``result.json``, ``screenshots/*.png``,
``trace-<viewport>.zip``) into the dedicated GridFS bucket
``frontend_artifacts`` (never the default ``fs`` bucket and never the
Feature-1 GridFS helpers).

Policy (binding, spec.md § 3 OQ-6): <=40 screenshots, <=5 MiB/screenshot,
<=20 MiB/trace, <=50 MiB total per run. Overflow priority: ``result.json``
first, then screenshots in path order, then traces. Policy failures drop the
file, emit an ``artifact_dropped`` audit event, and never fail the run.

Ingestion is idempotent on Celery retry: a file is skipped when a
``frontend_artifacts.files`` document already exists for the same
``(metadata.run_id, metadata.path)``.
"""

import json
import logging
import threading
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings

from core_ai.models.frontend_testing import new_artifact_id
from core_ai.mongo_utils import get_mongo_db
from core_ai.repository.frontend_audit_repo import record_audit

logger = logging.getLogger(__name__)

# ── Caps (OQ-6) ─────────────────────────────────────────────────────────────
MAX_SCREENSHOTS = 40
MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024
MAX_TRACE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024

SECRET_QUERY_PARAMS = {
    "token", "key", "secret", "password", "passwd", "sig", "signature",
    "auth", "apikey", "api_key",
}

_SAFE_NAME_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/"
)

class ArtifactDrop:
    """Record of a file dropped by artifact policy."""

    __slots__ = ("path", "reason")

    def __init__(self, path: str, reason: str):
        self.path = path
        self.reason = reason

    def __repr__(self):  # pragma: no cover - debugging aid
        return f"ArtifactDrop({self.path!r}, {self.reason!r})"


# ── Path / type classification ──────────────────────────────────────────────

def normalize_relpath(raw: str) -> Optional[str]:
    """Normalize a /out member name to a safe relative POSIX path, or None."""
    if not isinstance(raw, str) or not raw:
        return None
    path = raw.replace("\\", "/")
    if path.startswith("/"):
        return None  # absolute paths are never valid /out members
    while path.startswith("./"):
        path = path[2:]
    path = path.lstrip("/")
    if not path or path.startswith("/") or "\x00" in path:
        return None
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return None
    if any(ch not in _SAFE_NAME_CHARS for ch in path):
        return None
    return "/".join(parts)


def classify_path(relpath: str) -> Optional[str]:
    """Map a normalized /out-relative path to an artifact type, or None."""
    if relpath == "result.json":
        return "result"
    if relpath.startswith("screenshots/") and relpath.endswith(".png"):
        return "screenshot"
    if relpath.startswith("trace-") and relpath.endswith(".zip"):
        return "trace"
    return None


_CONTENT_TYPES = {
    "result": "application/json",
    "screenshot": "image/png",
    "trace": "application/zip",
}


def stored_filename(artifact_type: str, relpath: str, run_id: str,
                    viewport: Optional[str]) -> str:
    """Deterministic safe filename stored in GridFS and used in downloads."""
    base = relpath.rsplit("/", 1)[-1]
    if artifact_type == "result":
        return f"result-{run_id}.json"
    if artifact_type == "trace" and viewport:
        return f"trace-{run_id}-{viewport}.zip"
    if artifact_type == "trace":
        return f"trace-{run_id}-{base}"
    return base


# ── Validation (magic bytes) ────────────────────────────────────────────────

def validate_payload(artifact_type: str, data: bytes) -> Optional[str]:
    """Return a drop reason if the payload fails policy, else None."""
    if artifact_type == "screenshot":
        if len(data) < 8 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "bad_magic_bytes"
    elif artifact_type == "trace":
        if len(data) < 4 or not data.startswith(b"PK"):
            return "bad_magic_bytes"
    elif artifact_type == "result":
        try:
            parsed = json.loads(data.decode("utf-8"))
        except Exception:
            return "invalid_json"
        if not isinstance(parsed, dict):
            return "invalid_json"
    return None


# ── Sanitization (OQ-10) ────────────────────────────────────────────────────

def sanitize_url(url) -> Optional[str]:
    """Strip userinfo and secret-like query params from a URL for storage."""
    if not isinstance(url, str) or not url:
        return None
    try:
        parts = urlsplit(url)
    except Exception:
        return None
    netloc = parts.netloc
    if "@" in netloc:
        netloc = netloc.rsplit("@", 1)[-1]
    kept = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in SECRET_QUERY_PARAMS
    ]
    return urlunsplit((parts.scheme, netloc, parts.path,
                       urlencode(kept), parts.fragment))


# ── Viewport / page_url derivation ──────────────────────────────────────────

def _pages_index(result_json: Optional[dict]) -> Dict[str, dict]:
    """Map /out-relative screenshot path -> page dict from result_json."""
    index = {}
    if not isinstance(result_json, dict):
        return index
    for page in result_json.get("pages") or []:
        if not isinstance(page, dict):
            continue
        shot = page.get("screenshot")
        if isinstance(shot, str) and shot:
            index[shot] = page
    return index


def _traces_index(result_json: Optional[dict]) -> Dict[str, str]:
    """Map trace filename -> viewport name from result_json.traces."""
    index = {}
    if not isinstance(result_json, dict):
        return index
    traces = result_json.get("traces")
    if isinstance(traces, dict):
        for viewport, fname in traces.items():
            if isinstance(fname, str):
                index[fname] = str(viewport)
    return index


# ── Store interface ─────────────────────────────────────────────────────────

class ArtifactStore(ABC):
    """Interface for F6 artifact persistence (mirrors repo.py pattern)."""

    @abstractmethod
    def store_run_artifacts(self, run: dict, result_json: Optional[dict],
                            out_files: Dict[str, bytes]) -> dict:
        """Store eligible /out files; return artifacts metadata + drops."""

    @abstractmethod
    def get_artifact(self, run_id: str, artifact_id: str) -> Optional[dict]:
        """Return {content_type, filename, data, type, viewport} or None."""

    @abstractmethod
    def audit_drop(self, run: dict, drop: ArtifactDrop) -> None:
        """Record an artifact_dropped audit event (best effort)."""


class InMemoryArtifactStore(ArtifactStore):
    """In-memory store for unit tests. Never used in production paths."""

    def __init__(self):
        self._files: Dict[str, dict] = {}
        self._by_key: Dict[Tuple[str, str], str] = {}
        self.drops: List[ArtifactDrop] = []
        self.audit_events: List[dict] = []
        self._lock = threading.RLock()

    def store_run_artifacts(self, run: dict, result_json: Optional[dict],
                            out_files: Dict[str, bytes]) -> dict:
        return _store_common(self, run, result_json, out_files, memory=True)

    def get_artifact(self, run_id: str, artifact_id: str) -> Optional[dict]:
        with self._lock:
            doc = self._files.get(artifact_id)
            if doc is None or doc["metadata"]["run_id"] != run_id:
                return None
            return {
                "content_type": doc.get("contentType"),
                "filename": doc.get("filename"),
                "data": doc["_data"],
                "type": doc["metadata"].get("type"),
                "viewport": doc["metadata"].get("viewport"),
            }

    def audit_drop(self, run: dict, drop: ArtifactDrop) -> None:
        self.drops.append(drop)
        self.audit_events.append({
            "run_id": run.get("run_id"),
            "event_type": "artifact_dropped",
            "path": drop.path,
            "reason": drop.reason,
        })


class MongoArtifactStore(ArtifactStore):
    """GridFS-backed store using the dedicated frontend_artifacts bucket."""

    def __init__(self, db=None):
        self._db = db
        self._fs = None
        self._indexed = False

    def _gridfs(self):
        if self._fs is None:
            db = self._db if self._db is not None else get_mongo_db()
            if db is None:
                raise RuntimeError("MongoDB is not reachable")
            from gridfs import GridFS
            self._fs = GridFS(db, collection=settings.F6_ARTIFACTS_COLLECTION)
            self._db = db
        return self._fs

    def _files_col(self):
        if self._db is None:
            self._db = get_mongo_db()
            if self._db is None:
                raise RuntimeError("MongoDB is not reachable")
        return self._db["%s.files" % settings.F6_ARTIFACTS_COLLECTION]

    def _ensure_indexes(self):
        if not self._indexed:
            col = self._files_col()
            col.create_index("metadata.artifact_id", unique=True)
            col.create_index("metadata.run_id")
            self._indexed = True

    # -- low-level put/find used by _store_common -------------------------

    def find_by_path(self, run_id: str, path: str) -> Optional[dict]:
        doc = self._files_col().find_one(
            {"metadata.run_id": run_id, "metadata.path": path},
            {"metadata.artifact_id": 1},
        )
        if doc:
            meta = doc.get("metadata") or {}
            aid = meta.get("artifact_id")
            return {"artifact_id": aid} if aid else None
        return None

    def put_file(self, filename: str, content_type: str, data: bytes,
                 metadata: dict) -> str:
        fs = self._gridfs()
        self._ensure_indexes()
        try:
            file_id = fs.put(
                data,
                filename=filename,
                contentType=content_type,
                metadata=metadata,
            )
        except Exception as exc:
            # Unique-index race on artifact_id: re-read and reuse.
            existing = self.find_by_path(metadata["run_id"], metadata["path"])
            if existing:
                return existing["artifact_id"]
            raise
        return str(metadata["artifact_id"])

    def store_run_artifacts(self, run: dict, result_json: Optional[dict],
                            out_files: Dict[str, bytes]) -> dict:
        return _store_common(self, run, result_json, out_files, memory=False)

    def get_artifact(self, run_id: str, artifact_id: str) -> Optional[dict]:
        fs = self._gridfs()
        doc = self._files_col().find_one(
            {"metadata.artifact_id": artifact_id, "metadata.run_id": run_id}
        )
        if doc is None:
            return None
        try:
            grid_out = fs.get(doc["_id"])
            data = grid_out.read()
        except Exception as exc:
            logger.warning("[F6] artifact read failed for %s: %s", artifact_id, exc)
            return None
        meta = doc.get("metadata") or {}
        return {
            "content_type": doc.get("contentType") or "application/octet-stream",
            "filename": doc.get("filename") or artifact_id,
            "data": data,
            "type": meta.get("type"),
            "viewport": meta.get("viewport"),
        }

    def audit_drop(self, run: dict, drop: ArtifactDrop) -> None:
        # Spec 06 FR-005: route through the shared audit writer (best-effort).
        record_audit(
            "artifact_dropped",
            "worker",
            run.get("run_id"),
            changes={
                "path": drop.path,
                "reason": drop.reason,
                "project_id": run.get("project_id"),
                "user_id": run.get("user_id"),
            },
        )


# ── Shared store pipeline ───────────────────────────────────────────────────

def _put_via(store, kind: str, run: dict, relpath: str, data: bytes,
             artifact_type: str, viewport, page_url, filename: str) -> str:
    """Idempotent put through the store backend; returns artifact_id."""
    run_id = run["run_id"]
    if kind == "memory":
        key = (run_id, relpath)
        if key in store._by_key:
            return store._by_key[key]
        artifact_id = new_artifact_id()
        store._by_key[key] = artifact_id
        store._files[artifact_id] = {
            "filename": filename,
            "contentType": _CONTENT_TYPES[artifact_type],
            "_data": data,
            "metadata": {
                "artifact_id": artifact_id,
                "run_id": run_id,
                "user_id": run.get("user_id"),
                "project_id": run.get("project_id"),
                "type": artifact_type,
                "viewport": viewport,
                "page_url": page_url,
                "size_bytes": len(data),
                "path": relpath,
                "created_at": datetime.utcnow(),
            },
        }
        return artifact_id

    existing = store.find_by_path(run_id, relpath)
    if existing:
        return existing["artifact_id"]
    artifact_id = new_artifact_id()
    metadata = {
        "artifact_id": artifact_id,
        "run_id": run_id,
        "user_id": run.get("user_id"),
        "project_id": run.get("project_id"),
        "type": artifact_type,
        "viewport": viewport,
        "page_url": page_url,
        "size_bytes": len(data),
        "path": relpath,
        "created_at": datetime.utcnow(),
    }
    return store.put_file(filename, _CONTENT_TYPES[artifact_type], data, metadata)


def _store_common(store, run: dict, result_json: Optional[dict],
                  out_files: Dict[str, bytes], memory: bool) -> dict:
    """Shared ingestion pipeline for both store backends."""
    kind = "memory" if memory else "mongo"
    run_id = run.get("run_id")
    pages_index = _pages_index(result_json)
    traces_index = _traces_index(result_json)

    # ── Classify candidates ──────────────────────────────────────────────
    candidates = []  # (relpath, artifact_type, data)
    drops: List[ArtifactDrop] = []

    for raw_path, data in (out_files or {}).items():
        relpath = normalize_relpath(raw_path)
        if relpath is None:
            drops.append(ArtifactDrop(str(raw_path), "unsafe_path"))
            continue
        artifact_type = classify_path(relpath)
        if artifact_type is None:
            drops.append(ArtifactDrop(relpath, "unknown_type"))
            continue
        if not isinstance(data, (bytes, bytearray)):
            drops.append(ArtifactDrop(relpath, "not_bytes"))
            continue
        data = bytes(data)
        reason = validate_payload(artifact_type, data)
        if reason is not None:
            drops.append(ArtifactDrop(relpath, reason))
            continue
        candidates.append((relpath, artifact_type, data))

    # ── Apply caps with priority: result → screenshots (path order) → traces
    result_items = sorted(
        [c for c in candidates if c[1] == "result"], key=lambda c: c[0])
    shot_items = sorted(
        [c for c in candidates if c[1] == "screenshot"], key=lambda c: c[0])
    trace_items = sorted(
        [c for c in candidates if c[1] == "trace"], key=lambda c: c[0])

    kept: List[Tuple[str, str, bytes]] = []
    total_bytes = 0

    # result.json is kept first; it consumes budget but is never dropped for
    # exceeding the 50 MiB run ceiling (bounded upstream by the archive ceiling).
    for relpath, atype, data in result_items[:1]:
        kept.append((relpath, atype, data))
        total_bytes += len(data)
    for relpath, _atype, _data in result_items[1:]:
        drops.append(ArtifactDrop(relpath, "duplicate_result"))

    shot_count = 0
    for relpath, atype, data in shot_items:
        if shot_count >= MAX_SCREENSHOTS:
            drops.append(ArtifactDrop(relpath, "screenshot_count_cap"))
            continue
        if len(data) > MAX_SCREENSHOT_BYTES:
            drops.append(ArtifactDrop(relpath, "screenshot_too_large"))
            continue
        if total_bytes + len(data) > MAX_TOTAL_BYTES:
            drops.append(ArtifactDrop(relpath, "run_total_cap"))
            continue
        kept.append((relpath, atype, data))
        total_bytes += len(data)
        shot_count += 1

    for relpath, atype, data in trace_items:
        if len(data) > MAX_TRACE_BYTES:
            drops.append(ArtifactDrop(relpath, "trace_too_large"))
            continue
        if total_bytes + len(data) > MAX_TOTAL_BYTES:
            drops.append(ArtifactDrop(relpath, "run_total_cap"))
            continue
        kept.append((relpath, atype, data))
        total_bytes += len(data)

    # ── Store kept files ─────────────────────────────────────────────────
    artifacts: List[dict] = []
    screenshot_ids: Dict[str, str] = {}
    put_failures = 0

    for relpath, atype, data in kept:
        page = pages_index.get(relpath) if atype == "screenshot" else None
        page = pages_index.get(relpath) if atype == "screenshot" else None
        viewport = None
        page_url = None
        if atype == "screenshot":
            viewport = page.get("viewport") if page else None
            if viewport is None:
                # Fallback: filename suffix _desktop/_mobile
                if relpath.endswith("_desktop.png"):
                    viewport = "desktop"
                elif relpath.endswith("_mobile.png"):
                    viewport = "mobile"
            raw_url = page.get("url") if page else None
            page_url = sanitize_url(raw_url)
        elif atype == "trace":
            fname = relpath.rsplit("/", 1)[-1]
            viewport = traces_index.get(fname)
            if viewport is None:
                # Fallback: trace-<viewport>.zip name
                stem = fname[len("trace-"):-len(".zip")] \
                    if fname.startswith("trace-") else ""
                if stem in ("desktop", "mobile"):
                    viewport = stem

        filename = stored_filename(atype, relpath, run_id, viewport)
        try:
            artifact_id = _put_via(store, kind, run, relpath, data, atype,
                                   viewport, page_url, filename)
        except Exception as exc:
            logger.error("[F6] artifact put failed for %s (%s): %s",
                         relpath, run_id, exc)
            drops.append(ArtifactDrop(relpath, "put_failed"))
            put_failures += 1
            continue

        artifacts.append({
            "id": artifact_id,
            "type": atype,
            "viewport": viewport,
            "page_url": page_url,
            "content_type": _CONTENT_TYPES[atype],
            "size_bytes": len(data),
        })
        if atype == "screenshot":
            screenshot_ids[relpath] = artifact_id

    # FR-021: if every kept file failed to store, the backend is down — raise
    # so Celery retries (idempotent puts make the retry safe) instead of
    # committing a terminal status with silently missing artifacts.
    if kept and put_failures == len(kept):
        raise RuntimeError(
            f"artifact store unavailable: all {len(kept)} puts failed for {run_id}")

    for drop in drops:
        try:
            store.audit_drop(run, drop)
        except Exception:
            pass
        logger.warning("[F6] artifact dropped run=%s path=%s reason=%s",
                       run_id, drop.path, drop.reason)

    return {
        "artifacts": artifacts,
        "screenshot_ids": screenshot_ids,
        "drops": [{"path": d.path, "reason": d.reason} for d in drops],
        "artifacts_expired": False,
    }


# ── Accessors ───────────────────────────────────────────────────────────────

_store: Optional[ArtifactStore] = None
_store_lock = threading.RLock()


def get_artifact_store() -> ArtifactStore:
    """Get the current artifact store (Mongo by default)."""
    global _store
    with _store_lock:
        if _store is None:
            _store = MongoArtifactStore()
        return _store


def set_artifact_store(store: Optional[ArtifactStore]) -> None:
    """Set the artifact store (for tests). None resets to Mongo."""
    global _store
    with _store_lock:
        _store = store
