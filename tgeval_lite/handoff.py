#!/usr/bin/env python3
"""Spec 03 - the hand-off bundle between the local/back-end generation and the GitHub Actions sandbox.

pack   : results/ (finalize_batch output) + batch/ (select_batch output) -> handoff/<label>/ + <label>.tar.gz + <label>.tar.gz.sha256
verify : checks a handoff folder or tarball - every sha256, the schema, `version` as text, the image, the merge gate result,
         the prompt/eval_tag recorded at generation time, and handles chunked oversize rows according to policy.
"""
import argparse
import ast
import hashlib
import json
import re
import shutil
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 1
ARMS = ("ready", "raw")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_sums(root):
    root = Path(root)
    lines = [
        f"{sha256_file(p)}  {p.relative_to(root).as_posix()}"
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != "SHA256SUMS"
    ]
    (root / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def _infer_chunk_count(rdir: Path) -> int:
    manifest = rdir / "chunk_manifest.json"
    if manifest.exists():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "chunk_count" in data:
                return int(data["chunk_count"])
        except (OSError, ValueError, TypeError):
            pass
    units_dir = rdir / "units"
    if units_dir.exists():
        chunk_files = list(units_dir.glob("chunk_*.py"))
        if chunk_files:
            return len(chunk_files)
    return 1


def pack(results, batch, out_root, label, expected, oversize_ids=(), allow_chunked_oversize=True):
    results, batch, out_root = Path(results), Path(batch), Path(out_root)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", label):
        raise ValueError("Invalid label")
    state_path = results / "run_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))["rows"] if state_path.exists() else None
    if state is not None:
        frozen = json.loads((results / "run_manifest.json").read_text(encoding="utf-8"))
        if (frozen["prompt"], frozen["tag"]) != (expected["unit_prompt"], expected["eval_tag"]):
            raise ValueError("Manifest prompt or eval tag mismatch")
    root = out_root / label
    if root.exists():
        raise FileExistsError(root)
    (root / "rows").mkdir(parents=True)
    rows = []
    oversize_set = set(oversize_ids)
    chunked_oversize_ids = []

    for f in json.loads((batch / "batch.json").read_text(encoding="utf-8"))["files"]:
        d = f["dir"]
        rdir = root / "rows" / d
        meta = json.loads((batch / d / "meta.json").read_text(encoding="utf-8"))
        if not isinstance(meta["version"], str):
            raise ValueError("Expected text version")
        rdir.mkdir(parents=True)
        (rdir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        for arm in ARMS:
            src = results / f"merged_{arm}" / d
            if (src / "merged_test.py").exists():
                (rdir / arm).mkdir()
                for name in ("merged_test.py", "merge_report.json"):
                    if (src / name).exists():
                        shutil.copy(src / name, rdir / arm / name)

        units = {}
        precomputed_reason = None
        if state is not None:
            row = state[meta["id"]]
            if not row.get("done") or row["version"] != meta["version"]:
                raise ValueError(f"{d}: unfinished or version mismatch")
            source = results / meta["id"]
            manifest = json.loads((source / "chunk_manifest.json").read_text(encoding="utf-8"))
            if manifest != row["chunk_manifest"] or manifest["chunk_count"] != len(row["chunks"]):
                raise ValueError(f"{d}: chunk manifest mismatch")
            for name in ("chunk_manifest.json", "records_summary.json"):
                shutil.copy(source / name, rdir / name)
            units.update({p.name: p for p in (source / "units").glob("*.py")})
        else:
            # Pre-generation bundle (e.g. gold arm): accept manifests written by
            # evaluation.testgeneval.plan_units under results/<id>/.
            source = results / meta["id"]
            chunk_file = source / "chunk_manifest.json"
            if chunk_file.exists():
                manifest = json.loads(chunk_file.read_text(encoding="utf-8"))
                precomputed_reason = manifest.get("no_output_reason")
                shutil.copy(chunk_file, rdir / "chunk_manifest.json")
            if (source / "records_summary.json").exists():
                shutil.copy(source / "records_summary.json", rdir / "records_summary.json")
            units.update({p.name: p for p in (source / "units").glob("*.py")})
        for att in sorted((results / d).glob("attempt_*")):
            for p in (att / "units").glob("*.py"):
                units[p.name] = p
            if (att / "records_summary.json").exists():
                shutil.copy(att / "records_summary.json", rdir / "records_summary.json")
            if (att / "chunk_manifest.json").exists():
                shutil.copy(att / "chunk_manifest.json", rdir / "chunk_manifest.json")

        if units:
            (rdir / "units").mkdir()
            for name, p in units.items():
                shutil.copy(p, rdir / "units" / name)

        chunk_count = _infer_chunk_count(rdir)
        is_oversize = meta["id"] in oversize_set
        if is_oversize and chunk_count > 1:
            chunked_oversize_ids.append(meta["id"])

        rows.append({
            "dir": d,
            "id": meta["id"],
            "instance_id": meta["instance_id"],
            "image": meta["image"],
            "version": meta["version"],
            "is_oversize": is_oversize,
            "chunk_count": chunk_count,
            "no_output_reason": (row.get("no_output_reason") if state is not None
                                 else precomputed_reason),
            "arms": [a for a in ARMS if (rdir / a / "merged_test.py").exists()],
        })

    for name in ("run_manifest.json", "attempts.jsonl"):
        if (results / name).exists():
            shutil.copy(results / name, root / name)

    doc = {
        "schema": SCHEMA,
        "label": label,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "expected": expected,
        "oversize_policy": "chunked_allowed" if allow_chunked_oversize else "excluded",
        "oversize_excluded": [] if allow_chunked_oversize else sorted(oversize_set),
        "chunked_oversize_ids": sorted(set(chunked_oversize_ids)),
        "rows": rows,
    }
    (root / "HANDOFF.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    n = write_sums(root)
    tar_path = out_root / f"{label}.tar.gz"
    with tarfile.open(tar_path, "w:gz") as t:
        t.add(root, arcname=label)
    (out_root / f"{label}.tar.gz.sha256").write_text(f"{sha256_file(tar_path)}  {tar_path.name}\n", encoding="utf-8")
    return root, tar_path, n


def verify(path, expected=None, oversize_ids=(), tar_sha256=None, allow_chunked_oversize=True, arm=None):
    """-> list of problems (empty = the bundle is good)."""
    problems = []
    path = Path(path)
    tmp = None
    if path.is_file():
        if tar_sha256 and sha256_file(path) != tar_sha256.split()[0]:
            return ["tarball sha256 does not match the published .sha256"]
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        with tarfile.open(path) as t:
            t.extractall(tmp, filter="data")
        path = next(tmp.iterdir())
    root = path
    try:
        sums = root / "SHA256SUMS"
        if not sums.exists():
            return ["SHA256SUMS missing"]
        listed = {}
        for line in sums.read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            listed[name] = digest
        for name, digest in listed.items():
            f = root / name
            if not f.exists():
                problems.append(f"listed but missing: {name}")
            elif sha256_file(f) != digest:
                problems.append(f"hash mismatch: {name}")
        actual = {
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if p.is_file() and p.name != "SHA256SUMS"
        }
        for extra in sorted(actual - set(listed)):
            problems.append(f"file not covered by SHA256SUMS: {extra}")

        try:
            doc = json.loads((root / "HANDOFF.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return problems + [f"HANDOFF.json unreadable: {exc}"]

        if doc.get("schema") != SCHEMA:
            problems.append(f"schema {doc.get('schema')} != {SCHEMA}")
        if expected:
            for k in ("unit_prompt", "eval_tag"):
                if (doc.get("expected") or {}).get(k) != expected.get(k):
                    problems.append(f"{k}: bundle has {(doc.get('expected') or {}).get(k)!r}, expected {expected.get(k)!r}")
        if not doc.get("rows"):
            problems.append("HANDOFF.json lists no rows")

        seen = set()
        oversize_set = set(oversize_ids)
        for r in doc.get("rows", []):
            tag = r["dir"]
            if r["id"] in seen:
                problems.append(f"{tag}: duplicate id")
            seen.add(r["id"])

            if r["id"] in oversize_set:
                chunk_count = int(r.get("chunk_count") or 1)
                if not allow_chunked_oversize:
                    problems.append(f"{tag}: oversize row disallowed by policy")
                elif chunk_count < 2 or not (root / "rows" / tag / "chunk_manifest.json").exists():
                    problems.append(f"{tag}: oversize row missing chunking metadata/chunks")

            meta = json.loads((root / "rows" / tag / "meta.json").read_text(encoding="utf-8"))
            if not isinstance(meta.get("version"), str):
                problems.append(f"{tag}: version is not text")
            if not meta.get("image"):
                problems.append(f"{tag}: no image")
            chunk_file = root / "rows" / tag / "chunk_manifest.json"
            empty = r.get("no_output_reason") == "no_eligible_units"
            if chunk_file.exists():
                mapping = json.loads(chunk_file.read_text(encoding="utf-8"))
                groups = mapping.get("chunks", [])
                units = [u for g in groups for u in g["units"]]
                if (len(groups) != r["chunk_count"] or mapping["chunk_count"] != len(groups)
                        or len(set(units)) != len(units) or len(units) != mapping["unit_count"]
                        or any(not g["units"] for g in groups) or empty != (len(units) == 0)):
                    problems.append(f"{tag}: inconsistent chunk manifest")
            elif empty:
                problems.append(f"{tag}: missing empty manifest")
            if not r["arms"] and not empty and arm != "gold":
                problems.append(f"{tag}: no merged arm")
            if arm in ("raw", "ready") and arm not in r["arms"] and not empty:
                problems.append(f"{tag}: requested arm {arm} missing")
            for merged_arm in r["arms"]:
                merged = root / "rows" / tag / merged_arm / "merged_test.py"
                try:
                    ast.parse(merged.read_text(encoding="utf-8"))
                except SyntaxError as e:
                    problems.append(f"{tag}/{merged_arm}: merged file does not parse ({e.msg})")
                rep = json.loads((root / "rows" / tag / merged_arm / "merge_report.json").read_text(encoding="utf-8"))
                if not rep.get("ok"):
                    problems.append(f"{tag}/{merged_arm}: merge gate had failed: {rep.get('problems')}")
                if ("units_count" in rep and chunk_file.exists()
                        and rep["units_count"] != mapping.get("unit_count")):
                    problems.append(f"{tag}/{merged_arm}: units_count {rep['units_count']} "
                                    f"!= manifest {mapping.get('unit_count')}")
        return problems
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def export_arm(handoff_root, arm, out_root, parquet=None):
    """handoff rows/<dir>/<arm>/merged_test.py  ->  <out>/<dir>/{merged_test.py, meta.json}."""
    root, out = Path(handoff_root), Path(out_root)
    n = 0
    gold = None
    if arm == "gold":
        import pandas as pd
        gold = pd.read_parquet(parquet).set_index("id")["test_src"].to_dict()
    for r in json.loads((root / "HANDOFF.json").read_text(encoding="utf-8"))["rows"]:
        src = root / "rows" / r["dir"]
        if arm == "gold":
            d = out / r["dir"]
            d.mkdir(parents=True, exist_ok=True)
            (d / "merged_test.py").write_text(gold[r["id"]], encoding="utf-8")
            shutil.copy(src / "meta.json", d / "meta.json")
            n += 1
        elif arm in r["arms"]:
            d = out / r["dir"]
            d.mkdir(parents=True, exist_ok=True)
            shutil.copy(src / arm / "merged_test.py", d / "merged_test.py")
            shutil.copy(src / "meta.json", d / "meta.json")
            n += 1
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("pack")
    p.add_argument("--results", required=True)
    p.add_argument("--batch", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--expected", required=True)
    p.add_argument("--batches", help="batches_lite.json")
    p.add_argument("--strict-exclude-oversize", action="store_true")

    e = sub.add_parser("export-arm")
    e.add_argument("path")
    e.add_argument("--arm", choices=list(ARMS) + ["gold"], required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--parquet")

    v = sub.add_parser("verify")
    v.add_argument("path")
    v.add_argument("--expected")
    v.add_argument("--arm", choices=["gold", "ready", "raw"])
    v.add_argument("--batches")
    v.add_argument("--tar-sha256-file")
    v.add_argument("--strict-exclude-oversize", action="store_true")

    a = ap.parse_args(argv)
    if a.cmd == "export-arm":
        n = export_arm(a.path, a.arm, a.out, a.parquet)
        print(f"exported {n} row(s) of arm {a.arm}")
        return 0 if n else 1

    oversize = json.loads(Path(a.batches).read_text(encoding="utf-8")).get("oversize_ids", []) if getattr(a, "batches", None) else []
    expected = json.loads(Path(a.expected).read_text(encoding="utf-8")) if getattr(a, "expected", None) else None
    allow_chunked = not getattr(a, "strict_exclude_oversize", False)

    if a.cmd == "pack":
        root, tar, n = pack(a.results, a.batch, a.out, a.label, expected, oversize, allow_chunked_oversize=allow_chunked)
        print(f"packed {n} files -> {root} and {tar}")
        return 0

    sha = Path(a.tar_sha256_file).read_text(encoding="utf-8") if a.tar_sha256_file else None
    problems = verify(a.path, expected, oversize, sha, allow_chunked_oversize=allow_chunked, arm=a.arm)
    for pr in problems:
        print("PROBLEM:", pr)
    print("HANDOFF OK" if not problems else f"HANDOFF REJECTED ({len(problems)} problem(s))")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
