#!/usr/bin/env python3
"""Spec 03 - build the batch directory that `handoff.py pack` consumes.

Reads the runner input (lite-local/input.json, produced by run_batch.py
--prepare) plus test-lite.parquet for instance_id/base_commit/image, and writes:

    <out>/batch.json            {"files": [{"dir": <row dir>}, ...]}
    <out>/<row dir>/meta.json   {id, instance_id, repo, version, image, base_commit, code_file}

Row dir == dataset id (validated [\\w.-]+ upstream). version stays text.
Use --ids to build a smoke subset; the same command rebuilds the full batch.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lite_common import harness_image


def load_rows(input_json, parquet):
    import pandas as pd
    rows = json.loads(Path(input_json).read_text(encoding="utf-8"))
    df = pd.read_parquet(parquet)
    by_id = {str(r["id"]): r for _, r in df.iterrows()}
    out = []
    for row in rows:
        rid = row["id"]
        src = by_id.get(rid)
        if src is None:
            raise ValueError(f"{rid}: not in parquet")
        version = row["version"]
        if not isinstance(version, str):
            version = str(version)
        instance_id = src.get("instance_id") or rid.rsplit("-", 1)[0]
        out.append({
            "dir": rid,
            "meta": {
                "id": rid,
                "instance_id": instance_id,
                "repo": row["repo"],
                "version": version,
                "image": harness_image(row["repo"], version, instance_id),
                "base_commit": src.get("base_commit", ""),
                "code_file": row["code_file"],
            },
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", default="Ai_project/lite-local/input.json")
    ap.add_argument("--parquet", default="tgeval_lite/data/test-lite.parquet")
    ap.add_argument("--out", required=True)
    ap.add_argument("--ids", help="comma-separated subset of row ids")
    a = ap.parse_args(argv)

    rows = load_rows(a.input, a.parquet)
    if a.ids:
        wanted = set(a.ids.split(","))
        rows = [r for r in rows if r["dir"] in wanted]
        missing = wanted - {r["dir"] for r in rows}
        if missing:
            raise ValueError(f"unknown ids: {sorted(missing)}")
    if not rows:
        raise ValueError("empty batch")

    out = Path(a.out)
    if out.exists():
        raise FileExistsError(out)
    files = []
    for r in rows:
        d = out / r["dir"]
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps(r["meta"], indent=2, ensure_ascii=False), encoding="utf-8")
        files.append({"dir": r["dir"]})
    (out / "batch.json").write_text(json.dumps({"files": files}, indent=2), encoding="utf-8")
    print(f"wrote {len(files)} row(s) to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
