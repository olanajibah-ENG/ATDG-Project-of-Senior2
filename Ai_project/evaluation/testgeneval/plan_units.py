"""Pre-compute chunk manifests for Lite rows without any LLM call.

Runs the same deterministic planner path the plan job uses (PythonProcessor
analysis + python_adapter.list_units) and writes
<out>/<id>/chunk_manifest.json in exactly the shape run_batch.py persists, so a
pre-generation (e.g. gold-arm) handoff bundle can carry verified chunking
metadata. Generation later rewrites the same manifest from run_state.

Run inside ai_web:
    python -m evaluation.testgeneval.plan_units [--ids a,b] [--out lite-local/results]
"""
import argparse
import json
import os
from pathlib import Path

from .run_batch import atomic, chunks, freeze, read


def unit_ids(row):
    from core_ai.language_processors.python_processor import PythonProcessor
    from core_ai.services.test_generation.languages import python_adapter
    p = PythonProcessor()
    tree = p.parse_source_code(row["code_src"])
    analysis = {"class_diagram_data": p.generate_class_diagram_data(tree, p.extract_features(tree))}
    units, _ = python_adapter.list_units(row["code_file"], analysis)
    # The runner dedups unit ids (dict.fromkeys in Local.poll) before chunking;
    # duplicate definitions in one file collapse to a single work item.
    return list(dict.fromkeys(u["id"] for u in units))


def manifest_for(row, config):
    units = unit_ids(row)
    groups = chunks(units, config)
    return {
        "chunk_count": len(groups),
        "unit_count": len(units),
        "no_output_reason": None if units else "no_eligible_units",
        "chunks": [dict(index=i, units=g) for i, g in enumerate(groups)],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("lite-local/input.json"))
    ap.add_argument("--out", type=Path, default=Path("lite-local/results"))
    ap.add_argument("--ids", help="comma-separated subset")
    args = ap.parse_args()

    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "Ai_project.settings")
    django.setup()
    config = freeze()

    rows = read(args.data)
    if args.ids:
        wanted = set(args.ids.split(","))
        rows = [r for r in rows if r["id"] in wanted]
        missing = wanted - {r["id"] for r in rows}
        if missing:
            raise ValueError(f"unknown ids: {sorted(missing)}")
    for row in rows:
        manifest = manifest_for(row, config)
        atomic(args.out / row["id"] / "chunk_manifest.json", manifest)
        print(row["id"], "units:", manifest["unit_count"], "chunks:", manifest["chunk_count"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
