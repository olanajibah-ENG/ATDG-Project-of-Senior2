#!/usr/bin/env python3
"""Map GitHub Actions eval failures back to the Lite units that produced them.

Inputs (all optional except --merged and --logs):
  --merged   dir of <row_id>/merge_report.json      (results/merged_raw or merged_ready)
  --logs     dir containing *.eval.log              (eval-group-*/logs, merged)
  --results  dir containing results_*.jsonl         (eval-group-*/results, optional row status)
  --parquet  test-lite.parquet                      (optional id -> repo/version map)

Outputs:
  failures_by_unit.json  every failed/skipped test joined to its unit_id
  failures_summary.md    per-repo table for review

Classification per test/row:
  code_failure  assertion/type/attribute/import errors inside a real test run
                (repair candidate for a later selective repair-v2 pass)
  syntax_error  the merged file or a unit could not be parsed/collected
  parse_error   the harness could not apply/run the prediction (patch_failed)
  no_log        no usable eval log for the row (image pull failed, timeout...)
  timeout       pytest-timeout / harness timeout markers
"""
import argparse
import json
import re
import sys
from pathlib import Path

LOG_SUFFIX = ".full.eval.log"
FAILED_LINE = re.compile(r"^(FAILED|ERROR)\s+(\S+?)(?:\s+-\s+(.*))?$", re.MULTILINE)
SECTION = re.compile(r"^_{5,}\s*(.+?)\s*_{5,}\s*$", re.MULTILINE)
ERROR_LINE = re.compile(r"^E\s+([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Timeout|Blocked\w*))\b")
PARAM = re.compile(r"\[.*\]$")
NODE_TAIL = re.compile(r"::")

ROW_BAD = {
    "no_log": "no_log",
    "parse_error": "parse_error",
    "syntax_error": "syntax_error",
    "timeout": "timeout",
}
TEST_BAD = {"SyntaxError": "syntax_error", "Timeout": "timeout"}


def _strip_params(name):
    return PARAM.sub("", name or "")


def _nodeid_names(nodeid):
    """Candidate lookup keys from a pytest nodeid, most specific first."""
    parts = [_strip_params(p) for p in NODE_TAIL.split(nodeid.strip())]
    parts = [p for p in parts if p and not p.endswith(".py")]
    out = []
    for i in range(len(parts) - 1, -1, -1):
        tail = "::".join(parts[i:])
        if tail not in out:
            out.append(tail)
    if parts and parts[-1] not in out:
        out.append(parts[-1])
    return out


def _load_unit_map(report):
    """-> {lookup_key: unit_id}; prefers unit_source_map, falls back to tests."""
    out = {}
    for qname, info in (report.get("unit_source_map") or {}).items():
        uid = (info or {}).get("unit_id")
        if uid:
            out[qname] = uid
            out.setdefault(qname.split("::")[-1], uid)
    for name, uid in (report.get("tests") or {}).items():
        out.setdefault(name, uid)
    return out


def _lookup(units, nodeid):
    for key in _nodeid_names(nodeid):
        if key in units:
            return units[key], key
    # unique suffix match: 'TestA::test_x' vs stored 'test_x' or 'TestB::test_x'
    tail = _nodeid_names(nodeid)[-1] if _nodeid_names(nodeid) else ""
    hits = [u for k, u in units.items() if k == tail or k.endswith("::" + tail)]
    if len(set(hits)) == 1:
        return hits[0], tail
    return None, None


def _iter_test_blocks(text):
    """Yield (section_name, body) for pytest `____ name ____` traceback sections."""
    matches = list(SECTION.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        yield m.group(1).strip(), text[m.end():end]


def _section_name_unit(name):
    """'ERROR at setup of test_x' / 'TestClass.test_m' -> candidate names."""
    name = name.strip()
    name = re.sub(r"^(ERROR|FAILURES|FAILURE)\s+(at\s+\w+\s+of\s+)?", "", name)
    name = name.replace(".", "::")
    return _nodeid_names(name)


def parse_eval_log(path):
    """-> {"tests": [...], "row": {...}} from one *.eval.log file."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    result = {"tests": [], "row": {"classification": None, "detail": None}}

    full = text.split(">>>>> Tests config", 1)[-1] if ">>>>> Tests config" in text else ""
    compiled = bool(full) and ("Tests Passed" in full or "Tests Failed" in full
                               or "Some Tests Failed" in full)

    # per-test traceback blocks first (richer error_type/snippet)
    block_info = {}
    for name, body in _iter_test_blocks(text):
        errs = ERROR_LINE.findall(body)
        if not errs:
            continue
        snippet = next((ln.strip() for ln in body.splitlines() if ln.strip().startswith("E ")),
                       "")[:300]
        for cand in _section_name_unit(name):
            block_info.setdefault(cand, {"error_type": errs[-1].rsplit(".", 1)[-1],
                                          "snippet": snippet})
            break

    seen = set()
    for m in FAILED_LINE.finditer(text):
        kind, nodeid, reason = m.group(1), m.group(2), (m.group(3) or "").strip()
        if nodeid.startswith(("http", "/")) or "::" not in nodeid and ".py" not in nodeid:
            continue
        key = nodeid
        if key in seen:
            continue
        seen.add(key)
        info = None
        for cand in _nodeid_names(nodeid):
            if cand in block_info:
                info = block_info[cand]
                break
        if info is None and reason:
            em = re.match(r"([A-Za-z_][\w.]*(?:Error|Exception|Timeout|Exit|Interrupt))\b", reason)
            info = {"error_type": em.group(1).rsplit(".", 1)[-1] if em else None,
                    "snippet": reason[:300]}
        error_type = (info or {}).get("error_type")
        classification = TEST_BAD.get(error_type or "", "code_failure")
        if "timeout" in text.lower() and (error_type in (None, "Timeout")
                                          or "timeout" in (reason or "").lower()):
            classification = "timeout"
        result["tests"].append({
            "nodeid": nodeid, "kind": kind.lower(),
            "error_type": error_type, "snippet": (info or {}).get("snippet") or reason[:300],
            "classification": classification,
        })

    # row-level classification when nothing per-test was found
    row_cls = None
    if "patch failed" in text or "Evaluation failed" in text:
        row_cls = "parse_error"
    elif ">>>>> Tests config" not in text:
        row_cls = "no_log"
    elif re.search(r"timed?\s*out|Timeout", text) and not result["tests"]:
        row_cls = "timeout"
    elif "SyntaxError" in text and not result["tests"]:
        row_cls = "syntax_error"
    elif not compiled and not result["tests"]:
        row_cls = "no_log"
    result["row"] = {"classification": row_cls,
                     "detail": ("compiled" if compiled else
                                "no Tests config section" if ">>>>> Tests config" not in text
                                else "no compiled section")}
    return result


def _log_row_id(name):
    if not name.endswith(LOG_SUFFIX):
        return None
    stem = name[: -len(LOG_SUFFIX)]
    return stem.split(".")[0] or None


def _load_results(results_dir):
    out = {}
    if not results_dir:
        return out
    for p in sorted(Path(results_dir).rglob("results_*.jsonl")):
        try:
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    rid = rec.get("id") or rec.get("instance_id")
                    if rid:
                        out[rid] = rec
        except (OSError, ValueError):
            continue
    return out


def _load_repos(parquet):
    if not parquet:
        return {}
    try:
        import pyarrow.parquet as pq
        table = pq.read_table(parquet, columns=["id", "repo", "version"])
        return {r["id"]: r for r in table.to_pylist()}
    except Exception:
        return {}


def _repo_of(row_id, repos):
    if row_id in repos:
        return repos[row_id].get("repo")
    return row_id.split("__")[0] if "__" in row_id else row_id


def build(merged_root, logs_dir, results_dir=None, parquet=None):
    merged_root, logs_dir = Path(merged_root), Path(logs_dir)
    reports, unit_maps = {}, {}
    for rep in sorted(merged_root.glob("*/merge_report.json")):
        try:
            data = json.loads(rep.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rid = rep.parent.name
        reports[rid] = data
        unit_maps[rid] = _load_unit_map(data)

    row_status = _load_results(results_dir)
    repos = _load_repos(parquet)

    logs = {}
    for p in sorted(logs_dir.rglob("*.eval.log")) if logs_dir.is_dir() else []:
        rid = _log_row_id(p.name)
        if rid:
            logs.setdefault(rid, p)

    rows = {}
    for rid in sorted(set(reports) | set(logs) | set(row_status)):
        report = reports.get(rid) or {}
        parsed = parse_eval_log(logs[rid]) if rid in logs else {
            "tests": [], "row": {"classification": "no_log", "detail": "no eval log"}}
        units = unit_maps.get(rid, {})
        failures, unmapped = [], []
        for t in parsed["tests"]:
            uid, key = _lookup(units, t["nodeid"])
            entry = {"unit_id": uid, "test_name": t["nodeid"], "matched_key": key,
                     "error_type": t["error_type"], "snippet": t["snippet"],
                     "classification": t["classification"]}
            (failures if uid else unmapped).append(entry)
        status_rec = row_status.get(rid) or {}
        row_cls = parsed["row"]["classification"]
        if not row_cls:
            classes = {f["classification"] for f in failures}
            row_cls = ("code_failure" if "code_failure" in classes else
                       sorted(classes)[0] if classes else "ok")
        rows[rid] = {
            "repo": _repo_of(rid, repos),
            "instance_id": rid,
            "image": status_rec.get("image"),
            "status": status_rec.get("status"),
            "error_bucket": status_rec.get("error_bucket"),
            "row_classification": row_cls,
            "row_detail": parsed["row"].get("detail"),
            "merge_ok": report.get("ok"),
            "units_excluded": report.get("units_excluded"),
            "failures": failures,
            "unmapped_tests": unmapped,
        }
    return {"rows": rows}


def _md(data):
    lines = ["# Failures by unit", ""]
    counts = {}
    for rid, row in data["rows"].items():
        for f in row["failures"] + row["unmapped_tests"]:
            counts[f["classification"]] = counts.get(f["classification"], 0) + 1
    lines.append("classification counts: " +
                 (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none"))
    lines.append("")
    for rid in sorted(data["rows"]):
        row = data["rows"][rid]
        fails = row["failures"] + row["unmapped_tests"]
        if not fails and row["row_classification"] in (None, "ok"):
            continue
        lines.append(f"## {row['repo']} / {rid} — {row['row_classification']}")
        if row["row_detail"]:
            lines.append(f"- row: {row['row_detail']}"
                         + (f" (bucket={row['error_bucket']})" if row.get("error_bucket") else ""))
        for f in fails:
            uid = f["unit_id"] or "UNMAPPED"
            lines.append(f"- `{uid}` {f['classification']}/{f['error_type'] or '-'} "
                         f"{f['test_name']} — {(f['snippet'] or '')[:160]}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--merged", required=True, help="dir of <row_id>/merge_report.json")
    ap.add_argument("--logs", required=True, help="dir containing *.eval.log files")
    ap.add_argument("--results", help="dir containing results_*.jsonl (optional)")
    ap.add_argument("--parquet", help="test-lite.parquet for id -> repo (optional)")
    ap.add_argument("--out", default="failures_by_unit.json")
    ap.add_argument("--md", help="markdown summary path (default: <out>.md)")
    args = ap.parse_args()

    data = build(args.merged, args.logs, args.results, args.parquet)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    md = Path(args.md) if args.md else out.with_suffix(".md")
    md.write_text(_md(data), encoding="utf-8")
    n_fail = sum(len(r["failures"]) for r in data["rows"].values())
    n_unmapped = sum(len(r["unmapped_tests"]) for r in data["rows"].values())
    print(f"{len(data['rows'])} rows, {n_fail} mapped failures, {n_unmapped} unmapped -> {out}, {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
