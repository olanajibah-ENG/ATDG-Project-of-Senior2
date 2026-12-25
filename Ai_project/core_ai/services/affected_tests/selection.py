"""Cross-job ready-record selection. Never modifies original F1 records."""
from datetime import datetime, timezone
from pathlib import PurePosixPath

from .publication import canonical_digest


def _acceptance_order(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return float("-inf")
    if not isinstance(value, datetime):
        return float("-inf")
    try:
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()
    except (OverflowError, OSError, ValueError):
        return float("-inf")


def _record_key(record):
    if record["level"] == "integration":
        return (record.get("entry_unit_id"), tuple(sorted(record.get("member_unit_ids", ()))), "integration")
    return (record["unit_id"], record["level"])


def _artifact(record, version):
    evidence = record.get("evidence") or {}
    path, code = record.get("test_path"), record.get("test_code")
    if not isinstance(path, str) or not isinstance(code, str) or not code:
        return False
    parsed = PurePosixPath(path)
    if (parsed.is_absolute() or ".." in parsed.parts or str(parsed) != path or "\\" in path
            or not path.startswith("tests/generated/") or not path.endswith(".py")):
        return False
    import hashlib
    return (evidence.get("version_number") == version and evidence.get("test_sha256") == hashlib.sha256(code.encode()).hexdigest()
            and evidence.get("tests", 0) > 0 and evidence.get("tests") == evidence.get("passed"))


def select_records(candidates, *, head_signatures, signatures_by_version, head_groups, allowed_versions,
                   head_version, affected_units, mode):
    """Candidates pair a record with its originating integer version."""
    winners = {}
    excluded = []
    for record, version in candidates:
        reason = None
        if record.get("status") != "ready":
            continue
        if version not in allowed_versions:
            reason = "outside_head_ancestry"
        elif not _artifact(record, version):
            reason = "artifact_unavailable"
        else:
            level = record.get("level")
            if level not in ("unit", "edge", "integration"):
                reason = "obsolete"
            elif level == "integration":
                key = _record_key(record)
                members = key[1]
                if key not in head_groups or key[0] not in members:
                    reason = "obsolete"
                elif any(unit not in head_signatures or (
                    version != head_version and (head_signatures[unit] is None or signatures_by_version.get(version, {}).get(unit) != head_signatures[unit])
                ) for unit in members):
                    reason = "obsolete"
            elif record.get("unit_id") not in head_signatures or (
                version != head_version and (head_signatures[record["unit_id"]] is None or signatures_by_version.get(version, {}).get(record["unit_id"]) != head_signatures[record["unit_id"]])
            ):
                reason = "obsolete"
        if reason:
            excluded.append({"record_id": record["record_id"], "reason": reason})
            continue
        key = _record_key(record)
        rank = (-_acceptance_order(record.get("evidence", {}).get("accepted_at")), -version, record["record_id"])
        if key in winners:
            previous_rank, previous = winners[key]
            if rank >= previous_rank:
                excluded.append({"record_id": record["record_id"], "reason": "older_compatible_record"})
                continue
            excluded.append({"record_id": previous["record_id"], "reason": "older_compatible_record"})
        identity = canonical_digest([record["job_id"], record["record_id"]])
        winners[key] = (rank, {**record, "origin_version": version, "original_test_path": record["test_path"],
                              "test_path": f"tests/generated/f4/test_{identity}.py"})

    selected = []
    affected = set(affected_units)
    for _, record in sorted(winners.values(), key=lambda item: item[1]["record_id"]):
        covered = record.get("covered_unit_ids") if record["level"] == "integration" else [record["unit_id"]]
        if mode == "full" or affected.intersection(covered or []):
            selected.append(record)
        else:
            excluded.append({"record_id": record["record_id"], "reason": "unaffected"})
    return selected, sorted(excluded, key=lambda row: (row["record_id"], row["reason"]))
