from datetime import datetime
from hashlib import sha256

from core_ai.services.affected_tests.selection import select_records


def record(rid, job, unit, *, level="unit", accepted=None, version=1, **extra):
    code = "def test_value(): assert True"
    return {"record_id": rid, "job_id": job, "unit_id": unit, "level": level, "status": "ready",
            "test_path": "tests/generated/test_value.py", "test_code": code,
            "evidence": {"version_number": version, "test_sha256": sha256(code.encode()).hexdigest(),
                         "tests": 1, "passed": 1, "accepted_at": accepted}, **extra}


def test_winner_rank_and_collision_safe_staging():
    unit, other = "a.py::value", "b.py::value"
    records = [
        (record("a", "old", unit, accepted=datetime(2026, 1, 1)), 1),
        (record("b", "new", unit, accepted=datetime(2026, 2, 1)), 1),
        (record("c", "new", other, accepted=None), 1),
        (record("d", "new", unit, accepted=datetime(2026, 3, 1), version=3), 3),
    ]
    signatures = {unit: "sig", other: "sig"}
    selected, excluded = select_records(records, head_signatures=signatures, signatures_by_version={1: signatures},
        head_groups=set(), allowed_versions={1, 2}, head_version=2, affected_units={unit, other}, mode="subset")
    assert [row["record_id"] for row in selected] == ["b", "c"]
    assert len({row["test_path"] for row in selected}) == 2
    assert {row["record_id"]: row["reason"] for row in excluded} == {
        "a": "older_compatible_record", "d": "outside_head_ancestry"}


def test_signature_and_integration_membership_changes_are_obsolete():
    first, second = "a.py::f", "b.py::g"
    integration = record("i", "job", first, level="integration", entry_unit_id=first,
                         member_unit_ids=[first, second], covered_unit_ids=[first, second])
    unit = record("u", "job", second)
    selected, excluded = select_records([(integration, 1), (unit, 1)], head_signatures={first: "same", second: "new"},
        signatures_by_version={1: {first: "same", second: "old"}}, head_groups=set(),
        allowed_versions={1, 2}, head_version=2, affected_units={first}, mode="full")
    assert not selected
    assert all(row["reason"] == "obsolete" for row in excluded)
