"""
Unit tests for F6 retention purge (Spec 06 FR-008/FR-009).

Uses minimal fake collections — no Mongo required.
"""

from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from core_ai.services.frontend_testing import retention


class FakeResult:
    def __init__(self, modified=0, deleted=0):
        self.modified_count = modified
        self.deleted_count = deleted


class FakeCol:
    """Minimal pymongo-collection stand-in keyed on simple equality/$lt/$in."""

    def __init__(self, name="frontend_artifacts.files", docs=None):
        self.name = name
        self.docs = list(docs or [])
        self.database = {}

    def find(self, query, projection=None):
        out = []
        for doc in self.docs:
            if self._match(doc, query):
                out.append(doc)
        return iter(out)

    def _match(self, doc, query):
        for key, cond in query.items():
            if key == "$or":
                if not any(self._match(doc, sub) for sub in cond):
                    return False
                continue
            val = self._get(doc, key)
            if isinstance(cond, dict):
                for op, operand in cond.items():
                    if op == "$lt" and not (val is not None and val < operand):
                        return False
                    if op == "$in" and val not in operand:
                        return False
                    if op == "$ne" and val == operand:
                        return False
            elif val != cond:
                return False
        return True

    @staticmethod
    def _get(doc, dotted):
        cur = doc
        for part in dotted.split("."):
            if not isinstance(cur, dict):
                return None
            cur = cur.get(part)
        return cur

    def delete_one(self, query):
        for i, doc in enumerate(self.docs):
            if self._match(doc, query):
                del self.docs[i]
                return FakeResult(deleted=1)
        return FakeResult(deleted=0)

    def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not self._match(d, query)]
        return FakeResult(deleted=before - len(self.docs))

    def update_many(self, query, update):
        n = 0
        for doc in self.docs:
            if self._match(doc, query):
                for k, v in (update.get("$set") or {}).items():
                    doc[k] = v
                n += 1
        return FakeResult(modified=n)


# patch _delete_files' sibling lookup: FakeCol.database is a plain dict,
# but retention uses files_col.database[name] — support that.
def _make_files_col(docs):
    col = FakeCol("frontend_artifacts.files", docs)
    chunks = FakeCol("frontend_artifacts.chunks")
    col.database = _DbView(chunks)
    return col, chunks


class _DbView:
    def __init__(self, chunks):
        self._chunks = chunks

    def __getitem__(self, name):
        assert name == "frontend_artifacts.chunks", name
        return self._chunks


def _file_doc(fid, run_id, created):
    return {"_id": fid, "filename": "x.png", "length": 10,
            "metadata": {"run_id": run_id, "created_at": created}}


def test_purge_expired_artifacts_deletes_old_and_flags_runs():
    old = datetime.utcnow() - timedelta(days=40)
    new = datetime.utcnow() - timedelta(days=5)
    files_col, chunks_col = _make_files_col([
        _file_doc("f1", "fr_old", old),
        _file_doc("f2", "fr_new", new),
    ])
    chunks_col.docs = [{"_id": "c1", "files_id": "f1"}]
    runs_col = FakeCol("frontend_runs", [
        {"run_id": "fr_old", "artifacts_expired": False},
        {"run_id": "fr_new", "artifacts_expired": False},
    ])
    with patch.object(retention, "record_audit") as audit:
        out = retention.purge_expired_artifacts(files_col, runs_col)
    assert out["files_deleted"] == 1
    assert out["runs_flagged"] == 1
    assert [d["_id"] for d in files_col.docs] == ["f2"]
    assert chunks_col.docs == []
    old_run = next(d for d in runs_col.docs if d["run_id"] == "fr_old")
    assert old_run["artifacts_expired"] is True
    audit.assert_called_once()
    assert audit.call_args.args[0] == "updated"
    assert audit.call_args.args[1] == "system"


def test_purge_expired_artifacts_idempotent():
    old = datetime.utcnow() - timedelta(days=40)
    files_col, _ = _make_files_col([_file_doc("f1", "fr_old", old)])
    runs_col = FakeCol("frontend_runs", [
        {"run_id": "fr_old", "artifacts_expired": True},
    ])
    with patch.object(retention, "record_audit"):
        out = retention.purge_expired_artifacts(files_col, runs_col)
    assert out["files_deleted"] == 1
    # second run: nothing left
    with patch.object(retention, "record_audit"):
        out2 = retention.purge_expired_artifacts(files_col, runs_col)
    assert out2 == {"files_deleted": 0, "runs_flagged": 0}


def test_purge_old_runs_deletes_doc_and_cascades():
    old = datetime.utcnow() - timedelta(days=100)
    new = datetime.utcnow() - timedelta(days=10)
    runs_col = FakeCol("frontend_runs", [
        {"run_id": "fr_old", "created_at": old},
        {"run_id": "fr_new", "created_at": new},
    ])
    files_col, _ = _make_files_col([
        {"_id": "f9", "metadata": {"run_id": "fr_old"}},
    ])
    with patch.object(retention, "record_audit") as audit:
        out = retention.purge_old_runs(runs_col, files_col)
    assert out["runs_deleted"] == 1
    assert out["files_deleted"] == 1
    assert [d["run_id"] for d in runs_col.docs] == ["fr_new"]
    assert files_col.docs == []
    assert audit.call_args.args[0] == "deleted"


def test_purge_old_runs_keeps_recent():
    new = datetime.utcnow() - timedelta(days=10)
    runs_col = FakeCol("frontend_runs", [
        {"run_id": "fr_new", "created_at": new},
    ])
    files_col, _ = _make_files_col([])
    with patch.object(retention, "record_audit"):
        out = retention.purge_old_runs(runs_col, files_col)
    assert out == {"runs_deleted": 0, "files_deleted": 0}
