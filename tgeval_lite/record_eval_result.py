#!/usr/bin/env python3
"""Normalize harness eval logs into results_<idx>.jsonl for compute_metrics.py.

The harness writes one log per prediction named
    <id>.<model_name_or_path>.<setting>.eval.log        (setting = "full")
inside --logs. We parse the same markers the official reporter uses
(swebench_docker/swebench_utils.get_logs_eval):

    >>>>>>> Tests config full pred          section header
    >>>>>>> All Tests Passed                 filtered merged suite passed
    >>>>>>> Unfiltered Tests Passed          every extracted test passed
    CoverageLOG: <pct>%                      only on pass
    MutationLOG: <pct>%                      only when mutation ran

Mapping to compute_metrics fields (population stays every prediction row):
    any_pass  = filtered suite passed        (paper pass@1)
    all_pass  = unfiltered suite passed      (paper all pass@1)
    compiled  = a Tests config section exists (suite ran at all)
    coverage  = CoverageLOG percent / 100    (0.0 when absent)
    mutation  = MutationLOG percent / 100    (None when mutation skipped)
    counts    = None - per-test names are not recoverable from the log
    error_bucket = no_log | patch_failed | failed | ok
"""
import argparse
import json
import re
from pathlib import Path

TESTS_CONFIG = ">>>>> Tests config"
TESTS_PASSED = ">>>>> All Tests Passed"
TESTS_FAILED = ">>>>> Some Tests Failed"
UNFILTERED_PASSED = ">>>>> Unfiltered Tests Passed"
UNFILTERED_FAILED = ">>>>> Unfiltered Tests Failed"


def parse_full_section(text):
    """Return the 'full' section of the log, or None."""
    sections = text.split(TESTS_CONFIG)[1:]
    for sec in sections:
        header = sec.split("\n", 1)[0].split()
        if header and header[0] == "full":
            return sec
    return None


def parse_log(log_path):
    text = log_path.read_text(encoding="utf-8", errors="replace")
    sec = parse_full_section(text)
    if sec is None:
        return None
    passed = TESTS_PASSED in sec
    compiled = TESTS_PASSED in sec or TESTS_FAILED in sec
    cov = re.search(r"CoverageLOG:\s*([0-9.]+)%", sec)
    mut = re.search(r"MutationLOG:\s*([0-9.]+)%", sec)
    return {
        "test_passed": passed,
        "unfiltered_passed": UNFILTERED_PASSED in sec,
        "compiled": compiled,
        "coverage": float(cov.group(1)) / 100.0 if (cov and passed) else 0.0,
        "mutation": float(mut.group(1)) / 100.0 if mut else None,
        "patch_failed": "patch failed" in text or "Evaluation failed" in text,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", required=True)
    ap.add_argument("--predictions", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    logs_dir = Path(args.logs)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    preds = []
    with Path(args.predictions).open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                preds.append(json.loads(line))

    records = []
    for p in preds:
        rid = p.get("id") or p.get("row_dir") or p.get("instance_id")
        inst = str(p.get("instance_id", rid))
        log_name = f"{rid}.{args.model}.full.eval.log"
        log_file = logs_dir / log_name
        parsed = parse_log(log_file) if log_file.exists() else None

        if parsed is None:
            status = "no_log"
            rec = {"any_pass": 0, "all_pass": 0, "compiled": 0, "coverage": 0.0,
                   "mutation": None, "error_bucket": "no_log"}
        else:
            status = "ok"
            rec = {
                "any_pass": int(parsed["test_passed"]),
                "all_pass": int(parsed["unfiltered_passed"]),
                "compiled": int(parsed["compiled"]),
                "coverage": parsed["coverage"],
                "mutation": parsed["mutation"],
                "error_bucket": "parse_error" if parsed["patch_failed"] else (
                    None if parsed["test_passed"] else "failed"),
            }
        records.append({
            "id": rid,
            "instance_id": inst,
            "model": args.model,
            "arm": args.arm,
            "image": args.image,
            "status": status,
            "compiled": rec["compiled"],
            "any_pass": rec["any_pass"],
            "all_pass": rec["all_pass"],
            "coverage": rec["coverage"],
            "mutation": rec["mutation"],
            "error_bucket": rec["error_bucket"],
            "counts": None,
        })

    with out_path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"Recorded {len(records)} result(s) to {out_path}")


if __name__ == "__main__":
    main()
