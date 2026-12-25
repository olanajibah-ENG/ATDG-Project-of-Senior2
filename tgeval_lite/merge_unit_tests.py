#!/usr/bin/env python3
"""Spec 02 - merge a Lite row's unit outputs into one merged_test.py per arm.

Arms:
  ready : results/<id>/units/*.py      - accepted test_code (post-repair)
  raw   : results/<id>/raw_units/*.py  - first raw model answer per unit

Gate (merge_report.json):
  * every included unit parses with ast.parse (unparsable units are skipped
    and listed under "problems" so partial rows still evaluate)
  * test function / class names are unique across units
  * the merged file itself parses
  * pyflakes reports no undefined-name (F82x) or syntax (E9xx) findings;
    style findings (unused imports etc.) are kept under "warnings"
  * ok = merged parses AND unique names AND at least one unit included

Outputs results/merged_<arm>/<id>/{merged_test.py,merge_report.json}, which is
exactly what `handoff.py pack` copies into the bundle.

Run from the repository root:
    python tgeval_lite/merge_unit_tests.py --results Ai_project/lite-local/results [--ids a,b]
"""
import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ARMS = {
    "ready": "units",
    "raw": "raw_units",
}
FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL)
UNIT_HEADER = re.compile(r"^#\s*unit:\s*(\S+)", re.MULTILINE)


def unit_id_of(text, fallback):
    m = UNIT_HEADER.search(text)
    return m.group(1) if m else fallback


def extract_code(text):
    """Raw model answer -> python source: prefer fenced blocks, else the text."""
    blocks = FENCE.findall(text or "")
    if blocks:
        return max(blocks, key=len).strip("\n")
    return (text or "").strip("\n")


def test_names(tree):
    names = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
    return names


def pyflakes_issues(path):
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pyflakes", str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [], ["pyflakes unavailable"]
    problems, warnings = [], []
    for line in (proc.stdout + proc.stderr).splitlines():
        m = re.match(r".*?:(\d+):\d+:\s+([EF]\d+)\s+(.*)", line)
        if not m:
            continue
        (problems if m.group(2).startswith(("F82", "E9")) else warnings).append(line.strip())
    return problems, warnings


def merge_arm(row_dir, arm, out_root):
    src_dir = row_dir / ARMS[arm]
    if not src_dir.is_dir():
        return None
    units = []
    problems = []
    seen_names = {}
    tests = {}

    for path in sorted(src_dir.glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if arm == "raw":
            text = extract_code(text)
        uid = unit_id_of(text, path.stem)
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            problems.append(f"{path.name}: syntax error ({exc.msg})")
            continue
        names = test_names(tree)
        dup = [n for n in names if n in seen_names]
        if dup:
            problems.append(f"{path.name}: duplicate test names {sorted(set(dup))} "
                            f"(also in {seen_names[dup[0]]})")
            continue
        for n in names:
            seen_names[n] = path.name
            if n.startswith("test") or n[:1].isupper():
                tests[n] = uid
        units.append((uid, path.name, text))

    if not units:
        report = {"ok": False, "arm": arm, "problems": problems or ["no mergeable units"],
                  "warnings": [], "tests": {}}
        out = out_root / row_dir.name
        out.mkdir(parents=True, exist_ok=True)
        (out / "merge_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return out

    parts = [
        "# Merged by tgeval_lite/merge_unit_tests.py — do not edit",
        f"# arm: {arm} | row: {row_dir.name} | units: {len(units)}",
        "",
    ]
    for uid, name, text in units:
        parts += ["# ─────────────────────────────────────────────", f"# unit: {uid}  ({name})",
                  text.strip("\n"), ""]
    merged = "\n".join(parts) + "\n"

    parse_error = None
    try:
        ast.parse(merged)
    except SyntaxError as exc:
        parse_error = f"merged file does not parse: {exc.msg}"

    out = out_root / row_dir.name
    out.mkdir(parents=True, exist_ok=True)
    merged_path = out / "merged_test.py"
    merged_path.write_text(merged, encoding="utf-8", newline="\n")

    pyf_problems, pyf_warnings = ([], []) if parse_error else pyflakes_issues(merged_path)
    all_problems = problems + ([parse_error] if parse_error else [])
    if arm == "ready":
        # Strict gate: every accepted unit must survive the merge.
        all_problems += pyf_problems
        ok = parse_error is None and not problems and bool(units)
    else:
        # Raw arm is paper-comparable: unusable first answers are skipped and
        # recorded, but they do not sink the whole row. pyflakes findings are
        # informational only (raw text legitimately misses imports).
        pyf_warnings = pyf_problems + pyf_warnings
        ok = parse_error is None and bool(units)
    report = {
        "ok": ok,
        "arm": arm,
        "units": len(units),
        "skipped": len(problems),
        "problems": all_problems,
        "warnings": pyf_warnings,
        "tests": tests,
    }
    (out / "merge_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results", required=True)
    ap.add_argument("--arms", default="ready,raw")
    ap.add_argument("--ids", help="comma-separated subset of row ids")
    a = ap.parse_args()

    results = Path(a.results)
    wanted = set(a.ids.split(",")) if a.ids else None
    arms = [x.strip() for x in a.arms.split(",") if x.strip()]
    done = []
    for row_dir in sorted(results.iterdir()):
        if not row_dir.is_dir() or row_dir.name.startswith("merged_"):
            continue
        if wanted and row_dir.name not in wanted:
            continue
        if not any((row_dir / d).is_dir() for d in ARMS.values()):
            continue
        for arm in arms:
            out = merge_arm(row_dir, arm, results / f"merged_{arm}")
            if out is not None:
                done.append((row_dir.name, arm, out))
    for rid, arm, out in done:
        rep = json.loads((out / "merge_report.json").read_text())
        print(f"{rid} [{arm}] ok={rep['ok']} units={rep.get('units', 0)} problems={len(rep['problems'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
