"""
F6 Docker runner — the ONLY F6 module allowed to import ``docker`` (FR-001, FR-005).

``F6DockerRunner`` encapsulates every Docker SDK call used by Spec 04:
creating the per-run output volume, launching the ephemeral
``atdg-f6-runner:1`` container on the ``f6_runner`` network, waiting for it,
reading ``/out/result.json`` via ``get_archive()``, and always cleaning up
the container and volume in a ``finally`` block.

Runner containers are hardcoded to ``f6_runner`` — they must never be attached
to ``upm_network`` or ``f6_control`` (FR-016, FR-017).
"""

import io
import json
import logging
import os
import tarfile
import time
from dataclasses import dataclass
from typing import Optional

import docker  # the only third-party import in this module (FR-001)

logger = logging.getLogger(__name__)

RUNNER_NETWORK = "f6_runner"  # FR-016: hardcoded, never an env var
DEFAULT_TIMEOUT_SECONDS = 180
OUT_ARCHIVE_CEILING_BYTES = 50 * 1024 * 1024  # Spec 05: bound for whole-/out read


@dataclass
class RunResult:
    """In-process result of one runner container execution. Never persisted."""

    run_id: str
    started: bool = False
    exit_code: Optional[int] = None
    result_json: Optional[dict] = None
    start_error: Optional[str] = None
    timed_out: bool = False
    oom_killed: bool = False
    duration_s: float = 0.0
    # Spec 05: /out-relative POSIX path -> file bytes, captured before cleanup.
    out_files: Optional[dict] = None


def _read_result_json(container) -> Optional[dict]:
    """Read and parse ``/out/result.json`` from a (possibly stopped) container.

    ``container.get_archive()`` returns ``(byte_stream_generator, stat)``.
    The bytes are concatenated and unpacked as a tar archive in memory; the
    first regular file member is JSON-parsed. Returns ``None`` on any failure
    (missing file, corrupt tar, invalid JSON, dead container, ...).
    """
    try:
        chunks, _stat = container.get_archive("/out/result.json")
        raw = b"".join(chunks)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            member = None
            for m in tf.getmembers():
                if m.isfile():
                    member = m
                    break
            if member is None:
                return None
            extracted = tf.extractfile(member)
            if extracted is None:
                return None
            payload = json.loads(extracted.read().decode("utf-8"))
        return payload if isinstance(payload, dict) else None
    except Exception as exc:
        logger.warning("[F6] Could not read /out/result.json: %s", exc)
        return None


def _archive_out(container, ceiling_bytes: int = OUT_ARCHIVE_CEILING_BYTES) -> dict:
    """Read the whole ``/out`` directory from a (possibly stopped) container.

    Returns ``{relpath: bytes}`` for regular files, paths normalized to
    ``/out``-relative POSIX form. Reading stops once accumulated bytes exceed
    ``ceiling_bytes`` (partial map is still returned). Any failure — dead
    container, missing dir, corrupt tar — is logged and yields ``{}``;
    archival must never change run semantics (Spec 05 FR-003).
    """
    files: dict = {}
    total = 0
    try:
        chunks, _stat = container.get_archive("/out")
        raw = b"".join(chunks)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                name = member.name.replace("\\", "/")
                name = name.lstrip("/")
                # get_archive("/out") members are typically "out/..." or
                # "./out/..."; normalize to /out-relative.
                if name == "out":
                    continue
                for prefix in ("./out/", "out/"):
                    if name.startswith(prefix):
                        name = name[len(prefix):]
                        break
                if not name or name.startswith("/") or ".." in name.split("/"):
                    continue
                extracted = tf.extractfile(member)
                if extracted is None:
                    continue
                data = extracted.read()
                if total + len(data) > ceiling_bytes:
                    logger.warning(
                        "[F6] /out archive ceiling %s reached; skipping %s",
                        ceiling_bytes, name)
                    break
                files[name] = data
                total += len(data)
    except Exception as exc:
        logger.warning("[F6] Could not archive /out: %s", exc)
        return {}
    return files


class F6DockerRunner:
    """Runs one F6 smoke test inside an ephemeral runner container."""

    def __init__(self, docker_client=None):
        self._client = docker_client

    @property
    def client(self):
        """Lazily build the Docker client from ``DOCKER_HOST`` (FR-002)."""
        if self._client is None:
            self._client = docker.DockerClient(
                base_url=os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
            )
        return self._client

    def _settings_values(self):
        """Resolve runner image and timeout from Django settings, env fallback."""
        image = os.environ.get("F6_RUNNER_IMAGE", "atdg-f6-runner:1")
        timeout_s = os.environ.get("F6_RUNNER_TIMEOUT_SECONDS", "")
        try:
            from django.conf import settings

            image = getattr(settings, "F6_RUNNER_IMAGE", image) or image
            configured = getattr(settings, "F6_RUNNER_TIMEOUT_SECONDS", None)
            if configured is not None:
                timeout_s = str(configured)
        except Exception:
            pass
        try:
            timeout = int(timeout_s) if timeout_s else DEFAULT_TIMEOUT_SECONDS
        except (TypeError, ValueError):
            logger.warning("[F6] Invalid F6_RUNNER_TIMEOUT_SECONDS=%r; using %s",
                           timeout_s, DEFAULT_TIMEOUT_SECONDS)
            timeout = DEFAULT_TIMEOUT_SECONDS
        if timeout <= 0:
            logger.warning("[F6] Non-positive F6_RUNNER_TIMEOUT_SECONDS=%s; using %s",
                           timeout, DEFAULT_TIMEOUT_SECONDS)
            timeout = DEFAULT_TIMEOUT_SECONDS
        return image, timeout

    def run(self, run_spec: dict) -> RunResult:
        """Execute one smoke run and return a ``RunResult``.

        ``run_spec`` keys: ``run_id`` (str, required), ``run_spec_b64`` (str,
        required), ``timeout_s`` (int, optional override), ``secrets_b64``
        (str, optional — Spec 07 F6_SECRETS_B64 container env).
        """
        started_clock = time.time()
        run_id = run_spec["run_id"]
        run_spec_b64 = run_spec["run_spec_b64"]
        secrets_b64 = run_spec.get("secrets_b64")
        image, default_timeout = self._settings_values()
        try:
            timeout_s = int(run_spec.get("timeout_s") or default_timeout)
        except (TypeError, ValueError):
            timeout_s = default_timeout
        if timeout_s <= 0:
            timeout_s = default_timeout

        volume_name = f"f6-out-{run_id}"
        egress_proxy = os.environ.get("F6_EGRESS_PROXY", "http://f6_egress_proxy:3128")

        result = RunResult(run_id=run_id)
        container = None
        volume = None
        try:
            volume = self.client.volumes.create(
                name=volume_name,
                labels={"atdg.f6": "1", "f6.run_id": run_id},
            )
            container = self.client.containers.create(
                name=f"f6-run-{run_id}",
                image=image,
                network=RUNNER_NETWORK,
                read_only=True,
                tmpfs={"/tmp": "rw,nosuid,nodev,size=128m"},
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                pids_limit=256,
                mem_limit="1g",
                memswap_limit="1g",
                nano_cpus=1_000_000_000,
                shm_size=512 * 1024 * 1024,
                volumes={volume_name: {"bind": "/out", "mode": "rw"}},
                environment={
                    "F6_RUN_SPEC_B64": run_spec_b64,
                    "F6_EGRESS_PROXY": egress_proxy,
                    # Spec 07: plaintext secrets for ${secret:NAME} refs;
                    # base64 JSON, absent for smoke runs.
                    **({"F6_SECRETS_B64": secrets_b64} if secrets_b64 else {}),
                },
                labels={
                    "atdg.f6": "1",
                    "f6.run_id": run_id,
                    "f6.runner.expires": str(int(time.time()) + timeout_s + 600),
                },
                detach=True,
            )
            container.start()
            result.started = True
        except Exception as exc:
            result.start_error = str(exc)
            logger.error("[F6] Runner container failed to start for %s: %s", run_id, exc)
        else:
            try:
                wait_result = container.wait(timeout=timeout_s + 15)
                if isinstance(wait_result, dict):
                    result.exit_code = wait_result.get("StatusCode")
                else:
                    result.exit_code = wait_result
            except Exception as exc:
                logger.warning("[F6] container.wait timed out or failed for %s: %s", run_id, exc)
                result.timed_out = True
                result.exit_code = 124
                try:
                    container.kill()
                except Exception as kill_exc:
                    logger.warning("[F6] container.kill failed for %s: %s", run_id, kill_exc)
            try:
                container.reload()
                state = (container.attrs or {}).get("State") or {}
                if state.get("OOMKilled"):
                    result.oom_killed = True
                    result.exit_code = 137
            except Exception as exc:
                logger.warning("[F6] container.reload failed for %s: %s", run_id, exc)
            result.result_json = _read_result_json(container)
            result.out_files = _archive_out(container)
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception as exc:
                    logger.warning("[F6] container.remove failed for %s: %s", run_id, exc)
            try:
                self.client.volumes.get(volume_name).remove(force=True)
            except Exception as exc:
                logger.warning("[F6] volume.remove failed for %s: %s", volume_name, exc)

        result.duration_s = time.time() - started_clock
        return result

    def reap_expired(self) -> int:
        """Remove runner containers whose ``f6.runner.expires`` label has passed.

        Returns the number of containers removed. Never raises on an
        individual remove failure (logs and continues, FR-004).
        """
        now = time.time()
        removed = 0
        try:
            containers = self.client.containers.list(all=True, filters={"label": "atdg.f6=1"})
        except Exception as exc:
            logger.warning("[F6] reap_expired: could not list containers: %s", exc)
            return 0
        for container in containers:
            labels = getattr(container, "labels", None) or {}
            raw_expiry = labels.get("f6.runner.expires")
            if raw_expiry is None:
                continue
            try:
                expires_at = float(raw_expiry)
            except (TypeError, ValueError):
                continue
            if expires_at > now:
                continue
            try:
                container.remove(force=True)
                removed += 1
                logger.info("[F6] reaped expired runner container %s", getattr(container, "name", "?"))
            except Exception as exc:
                logger.warning("[F6] reap_expired: remove failed: %s", exc)
        return removed
