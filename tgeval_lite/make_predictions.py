#!/usr/bin/env python3
"""Build tasks.json and predictions.jsonl for the official TestGenEval harness.

Contract (facebookresearch/testgeneval @ HARNESS_COMMIT):
- tasks.json       : list of dataset rows; run_evaluation reads repo, version,
                     base_commit, preds_context, test_patch, test_file,
                     code_file, patch, id, instance_id. All come from the
                     parquet - the merged test content is NOT a task field.
- predictions.jsonl: one record per row with id, instance_id,
                     model_name_or_path and preds={"full": [<file text>]}.
                     Extra fields (image, row_dir, arm) are used by
                     split_predictions.py for grouping only.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lite_common import harness_image

TASK_FIELDS = [
    "id", "instance_id", "repo", "version", "base_commit", "patch",
    "test_patch", "test_file", "code_file", "preds_context", "baseline_covs",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--parquet", required=True)
    ap.add_argument("--merged-root", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--arm", default="gold", choices=["gold", "raw", "ready"])
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    merged_root = Path(args.merged_root)

    import pandas as pd
    df = pd.read_parquet(args.parquet)
    by_id = {str(r["id"]): r for _, r in df.iterrows()}

    tasks = []
    predictions = []

    for row_dir in sorted(merged_root.iterdir()):
        if not row_dir.is_dir():
            continue
        meta_path = row_dir / "meta.json"
        test_path = row_dir / "merged_test.py"
        if not (meta_path.exists() and test_path.exists()):
            continue

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        rid = str(meta["id"])
        src = by_id.get(rid)
        if src is None:
            raise ValueError(f"{rid}: row missing from parquet")

        task = {k: src[k] for k in TASK_FIELDS if k in src}
        task["id"] = rid
        task["instance_id"] = meta.get("instance_id") or task.get("instance_id") or rid
        tasks.append(task)

        version = str(task.get("version") or "")
        instance_id = str(task["instance_id"])
        predictions.append({
            "id": rid,
            "instance_id": instance_id,
            "model_name_or_path": args.model,
            "preds": {"full": [test_path.read_text(encoding="utf-8")]},
            "image": harness_image(task["repo"], version, instance_id),
            "row_dir": row_dir.name,
            "arm": args.arm,
        })

    (out_dir / "tasks.json").write_text(json.dumps(tasks, indent=2, ensure_ascii=False), encoding="utf-8")
    with (out_dir / "predictions.jsonl").open("w", encoding="utf-8") as f:
        for p in predictions:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    print(f"Wrote {len(tasks)} task(s) and {len(predictions)} prediction(s) to {out_dir}")


if __name__ == "__main__":
    main()
