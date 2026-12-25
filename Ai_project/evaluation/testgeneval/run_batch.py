"""TestGenEvalLite local runner. Prepare on host, execute inside ai_web."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import zipfile

SMOKE = ["sympy__sympy-20442-43", "sympy__sympy-22005-21", "sympy__sympy-18621-185"]

# Lite rows upload a single source file, so the sandbox has no manifests to derive
# dependencies from. Pin the project release itself; preflight installs it into /deps.
PIP_NAMES = {
    "astropy/astropy": "astropy", "django/django": "Django",
    "matplotlib/matplotlib": "matplotlib", "mwaskom/seaborn": "seaborn",
    "pallets/flask": "Flask", "pydata/xarray": "xarray",
    "pylint-dev/pylint": "pylint", "pytest-dev/pytest": "pytest",
    "scikit-learn/scikit-learn": "scikit-learn", "sphinx-doc/sphinx": "Sphinx",
    "sympy/sympy": "sympy",
}
PIP_VERSION_FIXES = {("pytest", "6.3"): "6.2.5"}   # no pytest 6.3 release on PyPI

_FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL)


def extract_code(text):
    """Raw model answer -> python source (same rule as tgeval_lite.merge_unit_tests)."""
    blocks = _FENCE.findall(text or "")
    if blocks:
        return max(blocks, key=len).strip("\n")
    return (text or "").strip("\n")


def syntax_ok(text):
    """Local form check only: ast.parse, no import, no execution."""
    try:
        ast.parse(extract_code(text))
        return True
    except (SyntaxError, ValueError):
        return False


def lite_requirements(row):
    name = PIP_NAMES.get(row["repo"])
    if not name:
        return None
    version = PIP_VERSION_FIXES.get((name.lower(), row["version"]), row["version"])
    return f"{name}=={version}"


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def prepare(source, target):
    import pyarrow.parquet as pq
    import io
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            name, = [n for n in z.namelist() if n.endswith(".parquet")]
            source = io.BytesIO(z.read(name))
    rows = pq.read_table(source, columns=["id", "version", "repo", "code_file", "code_src"]).to_pylist()
    if len(rows) != 160 or len({r["id"] for r in rows}) != 160:
        raise ValueError("Expected 160 unique Lite IDs")
    for row in rows:
        if not isinstance(row["version"], str) or not re.fullmatch(r"[\w.-]+", row["id"]):
            raise ValueError("Expected text version and safe id")
    atomic(target, rows)
    print("Prepared", len(rows), "rows without gold tests")


def freeze():
    from django.conf import settings as s
    from core_ai.ai_engine.llm_client import API_URL, LLMClient
    from core_ai.services.test_generation.prompts import repair, unit
    return dict(model=s.TESTGEN_LLM_MODEL, provider=API_URL, prompt=s.TESTGEN_UNIT_PROMPT,
                default_prompt=unit.PROMPT_VERSION, repair=repair.PROMPT_VERSION,
                levels=["unit"], tag=s.TESTGEN_EVAL_TAG, context=s.TESTGEN_CONTEXT_MODE,
                limit=s.TESTGEN_MAX_REQUESTS_PER_JOB, repairs=s.TESTGEN_MAX_REPAIR_ATTEMPTS,
                rounds=LLMClient.ROUNDS, max_tokens=s.TESTGEN_LLM_MAX_TOKENS)


def chunks(units, config):
    cost = (1 + config["repairs"]) * config["rounds"]
    size = min(20, config["limit"] // cost)
    if size < 1 or len(set(units)) != len(units):
        raise ValueError("Invalid budget or duplicate planned unit")
    return [units[i:i+size] for i in range(0, len(units), size)]


def retry(call):
    from pymongo.errors import AutoReconnect
    from kombu.exceptions import OperationalError
    for n in range(4):
        try:
            return call()
        except (ConnectionError, TimeoutError, AutoReconnect, OperationalError):
            if n == 3:
                raise
            time.sleep(2**n)


class Batch:
    def __init__(self, out, backend, config, digest, raw_only=False):
        self.out, self.api, self.config = out, backend, config
        self.raw_only = raw_only
        manifest = out / "run_manifest.json"
        expected = dict(config, dataset_sha256=digest, owner=backend.owner, raw_only=raw_only)
        self.path = out / "run_state.json"
        if manifest.exists():
            if read(manifest) != expected:
                raise ValueError("Frozen configuration, owner or dataset changed")
        elif self.path.exists():
            raise ValueError("Missing manifest")
        else:
            atomic(manifest, expected)
        self.state = read(self.path) if self.path.exists() else {"rows": {}}

    def save(self):
        cursor = self.state.get("cursor")
        if cursor:
            row = self.state["rows"][cursor["id"]]
            if "chunks" in row:
                root = self.out / row["id"]
                manifest = dict(chunk_count=row["chunk_count"], unit_count=row["unit_count"],
                                no_output_reason=row["no_output_reason"],
                                chunks=[dict(index=i, units=c["units"]) for i, c in enumerate(row["chunks"])])
                row["chunk_manifest"] = manifest
                atomic(root / "chunk_manifest.json", manifest)
                if row.get("done"):
                    atomic(root / "records_summary.json", [
                        dict(unit_id=u, status=r["status"], reason_code=r["reason"], file=r["file"],
                             requests=r.get("requests", 0), syntax=r.get("syntax"))
                        for c in row["chunks"] for u, r in c["results"].items()])
        atomic(self.path, self.state)

    def run(self, rows):
        for row in rows:
            rid = row["id"]
            state = self.state["rows"].setdefault(rid, {"id": rid, "version": row["version"]})
            if state.get("done"):
                continue
            if "chunks" not in state:
                self.state["cursor"] = dict(id=rid, chunk_idx=None, unit=None)
                self.save()
                self.api.upload(row, state, self.save)
                if not state.get("plan_job_id"):
                    state["plan_job_id"] = retry(lambda: self.api.create(state, rid+":plan", None, None))
                    self.save()
                plan = retry(lambda: self.api.poll(state["plan_job_id"]))
                if plan["status"] != "completed":
                    raise RuntimeError("Planning failed")
                units = plan["units"]
                # raw-only never repairs: size chunks for generate requests only
                budget = dict(self.config, repairs=0) if self.raw_only else self.config
                groups = chunks(units, budget)
                count = plan.get("definition_count", len(units))
                state.update(chunk_count=len(groups), unit_count=len(units), definition_count=count,
                             no_output_reason=None if units else "no_eligible_units",
                             oversize=count > 30 or len(groups) > 1,
                             chunks=[dict(units=g, task_id=state["task_id"],
                                          version_number=state["version_number"], attempt=0,
                                          results={}, jobs=[]) for g in groups])
                self.save()
            for idx, chunk in enumerate(state["chunks"]):
                if not chunk.get("done") and self.work(state, idx, chunk):
                    return 75
            state["done"] = True
            self.save()
            self.state["cursor"] = None
            self.save()
        return 0

    def work(self, row, idx, c):
        rid = row["id"]
        pending = [u for u in c["units"] if u not in c["results"]]
        cursor = self.state["cursor"] = dict(id=rid, chunk_idx=idx, unit=pending[0] if pending else None)
        if not c.get("active"):
            key = f"{rid}:{idx}:{c['attempt']+1}"
            c["intent"] = key
            self.save()
            jid = retry(lambda: self.api.create(row, key, pending, c.get("job_id")))
            c.update(job_id=jid, attempt=c["attempt"]+1, active=True)
            c["jobs"].append(dict(key=key, job_id=jid, units=pending))
            self.save()
        result = retry(lambda: self.api.poll(c["job_id"]))
        status = result["status"]
        stopped = status == "blocked_quota" or result.get("error") in ("model_unavailable", "gateway_unavailable")
        if not stopped and status not in ("completed", "completed_with_issues"):
            raise RuntimeError("Job failed: " + (result.get("error") or status))
        for uid in pending:
            cursor["unit"] = uid
            item = result["records"].get(uid)
            if not item:
                raise RuntimeError("Missing unit record")
            name = f"{idx:04d}_{c['units'].index(uid):02d}.py"
            raw = self.out / rid / "raw_units" / name
            if item.get("raw") and not raw.exists():
                atomic(raw, item["raw"])
            if stopped and item["unfinished"]:
                continue
            # raw-only: "generated" is the success terminal (no sandbox, no repair);
            # the full pipeline still treats it as incomplete at a final job
            if item["status"] == "pending" or (item["status"] == "generated" and not self.raw_only):
                raise RuntimeError("Incomplete terminal job")
            if item["status"] == "ready":
                if not item.get("test_code"):
                    raise RuntimeError("Missing ready code")
                atomic(self.out / rid / "units" / name, item["test_code"])
            entry = dict(status=item["status"], reason=item.get("reason_code"), file=name,
                         requests=item.get("provider_requests", 0))
            if self.raw_only:
                if item.get("raw"):
                    entry["syntax"] = "ok" if syntax_ok(item["raw"]) else "error"
                    entry["status"] = "syntax_error" if entry["syntax"] == "error" else "raw_generated"
                else:
                    entry["syntax"] = None
            c["results"][uid] = entry
            self.save()
        left = [u for u in pending if u not in c["results"]]
        c.update(active=False, done=not left)
        c["jobs"][-1]["status"] = status
        cursor.update(unit=result.get("stopped_unit") or (left or [None])[0],
                      reason="blocked_quota" if status == "blocked_quota" else result.get("error"))
        self.save()
        return stopped


class Local:
    def __init__(self, config, signup, raw_only=False):
        import requests
        from django.conf import settings
        from core_ai.services.test_generation.repo import get_job_repo
        self.jobs = get_job_repo()
        self.config = config
        self.raw_only = raw_only
        self.base = settings.UPM_INTERNAL_URL.rstrip("/") + "/api/upm/"
        self.http = requests.Session()
        self.auth = dict(username=os.environ["ATDG_USERNAME"], password=os.environ["ATDG_PASSWORD"])
        if signup:
            self.request("signup/", json=dict(self.auth, email=os.environ["ATDG_EMAIL"]))
        self.login()

    def login(self):
        user = self.request("login/", json=self.auth)
        if user["role_type"].upper() != "DEVELOPER":
            raise ValueError("Developer required")
        self.owner = str(user["user"]["id"])
        self.http.headers["Authorization"] = "Bearer " + user["access"]

    def request(self, path, **kwargs):
        import requests
        def send(refresh=True):
            try:
                response = self.http.request("POST" if kwargs else "GET", self.base+path,
                                             timeout=60, **kwargs)
            except (requests.Timeout, requests.ConnectionError):
                raise ConnectionError("UPM unavailable") from None
            if response.status_code == 401 and path != "login/" and refresh:
                self.login()
                return send(False)
            if response.status_code in (502, 503, 504):
                raise ConnectionError("UPM unavailable")
            if not response.ok:
                raise RuntimeError(f"UPM HTTP {response.status_code}")
            return response.json()
        # A lost POST response is ambiguous for non-idempotent UPM writes.
        return send() if kwargs and path != "login/" else retry(send)

    def upload(self, row, state, save):
        if "project_id" not in state:
            title = "tgeval-lite-" + row["id"]
            page = 1
            while True:
                data = self.request(f"projects/?page_size=100&page={page}")
                project = next((p for p in data["results"] if p["title"] == title), None)
                if project or not data["next"]:
                    break
                page += 1
            state["project_id"] = (project or self.request("projects/", json={"title": title}))["id"]
            save()
        if "task_id" not in state:
            path = row["code_file"]
            response = self.request(f"projects/{state['project_id']}/folder-upload/",
                                    files={"files": (Path(path).name, row["code_src"].encode())},
                                    data={"paths": path})
            state["task_id"] = response["task_id"]
            save()
        while "version_number" not in state:
            task = self.request(f"tasks/{state['task_id']}/")
            if task["status"] == "completed":
                if not task.get("version_number"):
                    raise RuntimeError("Upload missing version")
                state["version_number"] = task["version_number"]
                save()
            elif task["status"] in ("failed", "rejected"):
                raise RuntimeError("Upload failed")
            else:
                time.sleep(3)

    def create(self, row, key, units, previous):
        from core_ai.services.test_generation import readers, scope
        from core_ai.models.testgen import new_job
        from core_ai.celery_tasks.testgen_tasks import enqueue_advance
        project = row["project_id"]
        if self.request(f"projects/{project}/")["title"] != "tgeval-lite-" + row["id"]:
            raise ValueError("Project mismatch")
        selected = scope.resolve(dict(project_id=project, version_number=row["version_number"],
                                      levels=["unit"]), readers.get_reader())
        job = new_job(user_id=self.owner, project_id=project, version_number=selected.version_number,
                      levels=["unit"], paths=[], files=[dict(f, status="pending", analysis_requests=0,
                                                             requested_at=None, reason=None) for f in selected.files])
        job.update(idempotency_key=self.config["tag"] + (":raw" if self.raw_only else "") + ":" + key,
                   lite_freeze=self.config,
                   lite_plan_only=units is None,
                   lite_raw_only=bool(self.raw_only),
                   lite_requirements=lite_requirements(row),
                   skip_snapshot=True, max_model_requests=self.config["limit"])
        if units is not None:
            if previous:
                prior = self.jobs.get(previous)
                if not prior or any(prior.get(k) != job[k] for k in (
                        "user_id", "project_id", "version_number", "lite_freeze", "lite_raw_only")):
                    raise ValueError("Invalid resume source")
            job.update(lite_units=units, lite_previous=previous)
        current, created = self.jobs.create_or_replay(job)
        for field in ("project_id", "version_number", "lite_freeze", "lite_units", "lite_previous",
                      "lite_raw_only"):
            if current.get(field) != job.get(field):
                raise ValueError("Idempotency conflict")
        if created or current["stage"] == "queued":
            enqueue_advance(current["job_id"])
        return current["job_id"]

    def poll(self, jid):
        from core_ai.services.test_generation.records import get_record_repo, get_attempt_repo, _repairable
        from core_ai.services.test_generation.statuses import JobStatus
        while True:
            job = self.jobs.get(jid)
            if not job or str(job["user_id"]) != self.owner:
                raise ValueError("Unknown job")
            if job["status"] in JobStatus.FINAL:
                break
            time.sleep(3)
        result = dict(status=job["status"], error=(job.get("error") or {}).get("code"))
        if job.get("lite_plan_only"):
            units = (job.get("plan") or {}).get("units", [])
            return dict(result, definition_count=len(units), units=list(dict.fromkeys(u["id"] for u in units)))
        records = {r["unit_id"]: dict(r, unfinished=r["status"] in ("pending", "generated") or _repairable(r))
                   for r in get_record_repo().list(jid)}
        try:
            from core_ai.ai_engine.ledger import QuotaLedger
            dispatched = {}
            for entry in QuotaLedger().for_job(jid):
                if entry.get("status") in ("ok", "provider_error") and entry.get("record_id"):
                    dispatched[entry["record_id"]] = dispatched.get(entry["record_id"], 0) + 1
        except Exception:
            dispatched = {}
        for r in records.values():
            r["provider_requests"] = dispatched.get(r.get("record_id"), 0)
        # resumed chunks keep their answers in the previous job's attempts
        attempt_jobs = [jid] + [p for p in [job.get("lite_previous")] if p]
        for jid_ in attempt_jobs:
            for a in get_attempt_repo().list(jid_):
                if a["unit_id"] not in records:
                    continue
                if a["purpose"] == "generate" and a.get("answer_text"):
                    records[a["unit_id"]]["raw"] = a["answer_text"]
                if a.get("outcome") in ("quota_blocked", "model_unavailable", "blocked_quota", "environment_error"):
                    result["stopped_unit"] = a["unit_id"]
        return dict(result, records=records)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare", type=Path)
    parser.add_argument("--data", type=Path, default=Path("lite-local/input.json"))
    parser.add_argument("--out", type=Path, default=Path("lite-local/results"))
    parser.add_argument("--signup", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--raw-only", action="store_true",
                        help="generate unit answers only: no sandbox run, no repair; raw_units/ is the output")
    args = parser.parse_args()
    if args.prepare:
        prepare(args.prepare, args.data)
        return 0
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "Ai_project.settings")
    django.setup()
    config = freeze()
    if (not config["model"] or not config["tag"] or config["prompt"] != "unit-v5"
            or config["default_prompt"] != "unit-v5" or config["repair"] != "repair-v2"
            or config["limit"] != 30 or config["provider"] != "https://openrouter.ai/api/v1/chat/completions"):
        raise ValueError("Invalid Lite configuration")
    rows = read(args.data)
    by_id = {r["id"]: r for r in rows}
    if len(rows) != 160 or len(by_id) != 160 or any(not isinstance(r["version"], str) for r in rows):
        raise ValueError("Invalid dataset")
    digest = hashlib.sha256(args.data.read_bytes()).hexdigest()
    api = Local(config, args.signup, raw_only=args.raw_only)
    batch = Batch(args.out, api, config, digest, raw_only=args.raw_only)
    return batch.run([by_id[k] for k in SMOKE] if args.smoke else rows)


if __name__ == "__main__":
    raise SystemExit(main())
