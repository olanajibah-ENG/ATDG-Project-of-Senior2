#!/usr/bin/env python3
"""Spec 05/06 - the metrics, computed from results.jsonl + the handoff bundle (no network, no Docker).

Population = EVERY row of the handoff. A row with no output, no log, or no passing test counts as 0 in the paper-comparable
numbers (nothing is silently dropped); the "@pass" variants are conditional on a passing test and are labelled as such.
"""
import argparse
import ast
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

STRATA = {
    "pure_python": ["sympy", "pytest", "pylint", "sphinx", "flask", "seaborn", "xarray"],
    "framework": ["django"],
    "compiled": ["scikit-learn", "matplotlib", "astropy"],
}


def stratum_of(repo):
    name = repo.lower().split("/")[-1]
    return next((s for s, repos in STRATA.items() if name in repos), "other")


def load_handoff(root):
    root = Path(root)
    doc = json.loads((root / "HANDOFF.json").read_text(encoding="utf-8"))
    rows = {}
    for r in doc["rows"]:
        d = root / "rows" / r["dir"]
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        rs = json.loads((d / "records_summary.json").read_text(encoding="utf-8")) if (d / "records_summary.json").exists() else []
        rows[r["id"]] = {"meta": meta, "dir": r["dir"], "records": rs, "arms": r["arms"], "root": d}
        rows[r["id"]]["no_output_reason"] = r.get("no_output_reason")
    return rows


def latest_results(path, model):
    best = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r["model"] == model:
                best[r["id"]] = r
    return best


def row_metrics(row, res, arm):
    out = {
        "any": 0, "all": 0, "compiled": 0, "cov": 0.0, "cov_pass": None,
        "mut": 0.0, "mut_pass": None, "bucket": None,
        "tests_passed": 0, "tests_total": 0, "units_all": 0, "units_any": 0, "units": 0,
    }
    merge = row["root"] / arm / "merge_report.json"
    merge_rep = json.loads(merge.read_text(encoding="utf-8")) if merge.exists() else {}
    unit_of = merge_rep.get("tests", {})
    out["units_excluded"] = merge_rep.get("units_excluded", 0)
    if arm != "gold" and arm not in row["arms"]:
        out["bucket"] = "no_output"
        out["units"] = 0
        return out
    if res is None:
        out["bucket"] = "no_log"
        out["units"] = len(set(unit_of.values()))
        return out
    if res.get("status") != "ok":
        out["bucket"] = res.get("status")
        out["units"] = len(set(unit_of.values()))
        return out
    out["any"], out["all"], out["compiled"] = int(res["any_pass"]), int(res["all_pass"]), int(res["compiled"])
    if res["any_pass"]:
        out["cov"] = res["coverage"] or 0.0
        out["cov_pass"] = out["cov"]
        if res.get("mutation") is not None:
            out["mut"] = res["mutation"]
            out["mut_pass"] = res["mutation"]
    else:
        out["bucket"] = res.get("error_bucket") or "failed"
    c = res.get("counts")
    if c:
        out["tests_passed"], out["tests_total"] = c["passed"], c["total"]
        passed = set(c["passed_names"])
        by_unit = defaultdict(list)
        for test, unit in unit_of.items():
            by_unit[unit].append(test in passed)
        out["units"] = len(by_unit)
        out["units_all"] = sum(all(v) for v in by_unit.values())
        out["units_any"] = sum(any(v) for v in by_unit.values())
    else:
        out["units"] = len(set(unit_of.values()))
    return out


def weighted_mean(values_by_stratum, weights):
    num = den = 0.0
    for s, vals in values_by_stratum.items():
        if vals:
            num += weights[s] * sum(vals) / len(vals)
            den += weights[s]
    return num / den if den else None


def bootstrap(by_stratum, weights, reps=2000, seed=20261221):
    rng = random.Random(seed)
    stats = []
    for _ in range(reps):
        sample = {s: [rng.choice(v) for _ in v] for s, v in by_stratum.items() if v}
        stats.append(weighted_mean(sample, weights))
    stats = sorted(x for x in stats if x is not None)
    return [round(stats[int(.025 * len(stats))], 4), round(stats[int(.975 * len(stats)) - 1], 4)] if stats else None


def planned_units_coverage(source, unit_ids, missing_lines):
    """Share of the statement lines inside the planned units that were executed."""
    tree = ast.parse(source)
    wanted = {u.split("::", 1)[-1] for u in unit_ids}
    ranges = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in wanted:
            ranges.append(node)
        elif isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and f"{node.name}.{m.name}" in wanted:
                    ranges.append(m)
    stmt_lines = set()
    for fn in ranges:
        for n in ast.walk(fn):
            if n is fn:
                continue
            if isinstance(n, ast.stmt) and not (isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant)):
                stmt_lines.add(n.lineno)
    if not stmt_lines:
        return None
    missing = set(missing_lines) & stmt_lines
    return round(1 - len(missing) / len(stmt_lines), 4)


def attach_planned_units_coverage(rows, res, cov_reports_dir=None):
    scores = []
    missing_rows = 0
    for rid, r in rows.items():
        cov_file = Path(cov_reports_dir) / f"{rid}.json" if cov_reports_dir else (r["root"] / "coverage.json")
        src_file = r["root"] / "source.py"
        if not (cov_file.exists() and src_file.exists()):
            missing_rows += 1
            continue
        payload = json.loads(cov_file.read_text(encoding="utf-8"))
        val = planned_units_coverage(
            src_file.read_text(encoding="utf-8"),
            payload.get("unit_ids", []),
            payload.get("missing_lines", []),
        )
        if val is not None:
            scores.append(val)
        else:
            missing_rows += 1
    res["planned_units_coverage"] = {
        "mean": round(sum(scores) / len(scores), 4) if scores else None,
        "rows_scored": len(scores),
        "rows_unavailable": missing_rows,
        "note": "Supplementary AST-scoped metric; separate from official harness coverage",
    }


def compute(rows, results, arm, weights=None, reps=2000, seed=20261221):
    per = {rid: row_metrics(r, results.get(rid), arm) for rid, r in rows.items()}
    strata = {rid: stratum_of(r["meta"]["repo"]) for rid, r in rows.items()}
    by = lambda key: {s: [per[i][key] for i in per if strata[i] == s] for s in set(strata.values())}
    if weights is None:
        counts = Counter(strata.values())
        total = sum(counts.values())
        weights = {s: c / total for s, c in counts.items()}
    n = len(per)
    res = {"arm": arm, "rows": n, "strata": dict(Counter(strata.values()))}
    res["no_eligible_units"] = sorted(i for i, row in rows.items()
                                      if row.get("no_output_reason") == "no_eligible_units")
    for name, key in (("any_pass", "any"), ("all_pass", "all"), ("compiled", "compiled"), ("coverage", "cov")):
        vals = [per[i][key] for i in per]
        res[name] = {
            "mean": round(sum(vals) / n, 4) if n else None,
            "weighted": round(weighted_mean(by(key), weights), 4) if n else None,
            "ci95": bootstrap(by(key), weights, reps, seed) if n else None,
        }
    cp = [per[i]["cov_pass"] for i in per if per[i]["cov_pass"] is not None]
    res["coverage_at_pass"] = {"mean": round(sum(cp) / len(cp), 4) if cp else None, "rows": len(cp)}
    mp = [per[i]["mut_pass"] for i in per if per[i]["mut_pass"] is not None]
    res["mutation_at_pass"] = {"mean": round(sum(mp) / len(mp), 4) if mp else None, "rows": len(mp)}
    tp = sum(p["tests_passed"] for p in per.values())
    tt = sum(p["tests_total"] for p in per.values())
    ua = sum(p["units_all"] for p in per.values())
    un = sum(p["units"] for p in per.values())
    res["test_pass_rate"] = {"value": round(tp / tt, 4) if tt else None, "passed": tp, "total": tt}
    res["unit_all_pass"] = {"value": round(ua / un, 4) if un and tt else None, "units": un}
    res["error_buckets"] = dict(Counter(p["bucket"] for p in per.values() if p["bucket"]))
    fa = sum(1 for r in rows.values() for rec in r["records"] if rec.get("reason_code") == "suspected_code_bug")
    nrec = sum(len(r["records"]) for r in rows.values())
    res["false_accusations"] = {
        "records": fa,
        "of": nrec,
        "rate": round(fa / nrec, 4) if nrec else None,
        "note": "Lite sources are correct by construction: every suspected_code_bug is a false accusation",
    }
    res["not_scored"] = sorted(i for i, p in per.items() if p["bucket"] in ("no_output", "no_log", "parse_error", "no_full_section"))
    res["excluded_units"] = {
        "count": sum(p["units_excluded"] for p in per.values()),
        "rows": sum(1 for p in per.values() if p["units_excluded"]),
        "note": ("Units dropped by the Spec-02 merge gate (unparseable or "
                 "pyflakes-failing). Excluding broken raw units can inflate "
                 "all_pass relative to the paper; report this count next to "
                 "any_pass/all_pass when comparing arms."),
    }
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--handoff", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--arm", choices=["ready", "raw", "gold"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cov-reports", help="Optional directory containing <row_id>.json coverage reports")
    ap.add_argument("--reps", type=int, default=2000)
    a = ap.parse_args(argv)
    rows = load_handoff(a.handoff)
    res = compute(rows, latest_results(a.results, a.model), a.arm, reps=a.reps)
    attach_planned_units_coverage(rows, res, a.cov_reports)
    Path(a.out).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"{res['rows']} rows | any {res['any_pass']['mean']} | all {res['all_pass']['mean']} | "
        f"coverage {res['coverage']['mean']} | not scored {len(res['not_scored'])} | "
        f"false accusations {res['false_accusations']['records']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
