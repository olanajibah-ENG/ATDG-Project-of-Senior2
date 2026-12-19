"""Coverage row eligibility and aggregation for F4 publication."""


def _ratio(covered, total):
    return round(100 * covered / total, 2) if total else 100.0


def merge_rows(measured, baseline, *, python_paths, touched_paths, eligible_units, executed_units, mode):
    """Return an official report only when every relevant head row is defensible."""
    if not measured:
        return None
    current = {row["file"]: row for row in measured["files"]}
    previous = {row["file"]: row for row in (baseline or {}).get("files", [])}
    expected = set(python_paths)
    touched = set(touched_paths)
    exercised = set(executed_units)
    rows = []
    for path in sorted(expected):
        if mode == "subset" and path not in touched:
            row = previous.get(path)
            provenance = "carried_forward"
        else:
            required = {unit for unit in eligible_units if unit.partition("::")[0] == path}
            if mode == "subset" and not required <= exercised:
                return None
            row = current.get(path)
            provenance = mode
        if not row or any(key not in row for key in ("statements", "covered", "branches", "branches_covered")):
            return None
        rows.append({**row, "provenance": provenance})
    totals = {key: sum(row[key] for row in rows) for key in ("statements", "covered", "branches", "branches_covered")}
    totals["line_pct"] = _ratio(totals["covered"], totals["statements"])
    totals["branch_pct"] = _ratio(totals["branches_covered"], totals["branches"])
    totals["combined_pct"] = _ratio(totals["covered"] + totals["branches_covered"], totals["statements"] + totals["branches"])
    return {**measured, "files": rows, "totals": totals, "scope": mode}
