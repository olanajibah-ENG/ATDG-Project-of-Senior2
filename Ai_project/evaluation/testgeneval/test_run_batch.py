import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluation.testgeneval.run_batch import Batch, read

CONFIG = dict(model="fixture", provider="fake", limit=30, repairs=2, rounds=2)
ROW = dict(id="sympy-1", version="1.10")


class Fake:
    owner = "dev"

    def __init__(self, path, count):
        self.path = path
        self.units = [str(n) for n in range(count)]
        self.jobs = {}
        self.calls = []
        self.failure = None
        self.block = False
        self.raw_mode = False
        self.pending_unit = None

    def upload(self, row, state, save):
        state.update(task_id="task", version_number=7)
        save()

    def create(self, state, key, units, previous):
        if units is None:
            return "plan"
        self.calls.append((key, units, previous))
        jid = self.jobs.setdefault(key, "job" + str(len(self.jobs)+1))
        if self.failure:
            failure, self.failure = self.failure, None
            raise failure
        return jid

    def poll(self, jid):
        state = read(self.path)["rows"][ROW["id"]]
        if jid == "plan":
            assert state["plan_job_id"] == jid
            return dict(status="completed", units=self.units)
        chunk, = [c for c in state["chunks"] if c.get("job_id") == jid]
        assert (chunk["task_id"], chunk["version_number"]) == ("task", 7)
        records = {}
        for i, u in enumerate(self.calls[-1][1]):
            if self.raw_mode:
                if u == self.pending_unit:
                    records[u] = dict(status="pending", raw=None, unfinished=True,
                                      reason_code=None)
                    continue
                raw = "def broken(:\n" if u == "1" else "```python\ndef test_%s():\n    assert True\n```" % u
                records[u] = dict(status="generated", raw=raw, unfinished=False,
                                  reason_code=None)
                continue
            status = "pending" if self.block and i >= 2 else "ready"
            if u == "3" and not self.block:
                status = "test_failed"
            records[u] = dict(status=status, test_code="pass", raw="original", unfinished=status=="pending")
        return dict(status="blocked_quota" if self.block else "completed_with_issues", records=records)


class Tests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.out = Path(d.name)
        self.api = Fake(self.out/"run_state.json", 4)

    def batch(self):
        return Batch(self.out, self.api, CONFIG, "digest")

    def state(self):
        return read(self.api.path)["rows"][ROW["id"]]

    def test_large(self):
        self.api.units = list(map(str, range(31)))
        self.assertEqual(self.batch().run([ROW]), 0)
        row = self.state()
        self.assertEqual(row["version"], "1.10")
        self.assertEqual(row["chunk_count"], 7)
        self.assertEqual([u for c in row["chunks"] for u in c["units"]], self.api.units)
        self.assertTrue(all(len(c["units"])*6 <= 30 for c in row["chunks"]))
        self.assertEqual(row["chunks"][0]["results"]["3"]["status"], "test_failed")
        self.assertTrue(row["done"])

    def test_resume(self):
        self.api.block = True
        self.assertEqual(self.batch().run([ROW]), 75)
        self.assertEqual(read(self.api.path)["cursor"]["unit"], "2")
        self.api.block = False
        with patch("evaluation.testgeneval.run_batch.chunks", side_effect=AssertionError):
            self.assertEqual(self.batch().run([ROW]), 0)
        self.assertEqual(self.api.calls, [("sympy-1:0:1", self.api.units, None),
                                          ("sympy-1:0:2", ["2", "3"], "job1")])
        self.assertEqual(self.state()["chunks"][0]["attempt"], 2)

    def test_crash_after_create(self):
        self.api.failure = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.batch().run([ROW])
        self.assertEqual(self.state()["chunks"][0]["attempt"], 0)
        self.batch().run([ROW])
        self.assertEqual(self.api.calls[0], self.api.calls[1])
        self.assertEqual(len(self.api.jobs), 1)
        self.assertEqual(self.state()["chunks"][0]["attempt"], 1)

    @patch("evaluation.testgeneval.run_batch.time.sleep")
    def test_timeout(self, _):
        self.api.failure = TimeoutError
        self.batch().run([ROW])
        self.assertEqual(self.api.calls[0], self.api.calls[1])
        self.assertEqual(len(self.api.jobs), 1)

    def test_drift(self):
        self.batch()
        for field in ("provider", "model"):
            with self.assertRaises(ValueError):
                Batch(self.out, self.api, dict(CONFIG, **{field:"different"}), "digest")

    def test_raw_only_accepts_generated_and_checks_syntax(self):
        self.api.raw_mode = True
        self.api.units = list(map(str, range(31)))
        batch = Batch(self.out, self.api, CONFIG, "digest", raw_only=True)
        self.assertEqual(batch.run([ROW]), 0)
        row = self.state()
        # repairs=0 in the budget: cost=rounds=2 -> 15 units per chunk, not 5
        self.assertEqual(row["chunk_count"], 3)
        results = {u: r for c in row["chunks"] for u, r in c["results"].items()}
        self.assertEqual(results["1"]["status"], "syntax_error")
        self.assertEqual(results["1"]["syntax"], "error")
        self.assertEqual(results["0"]["status"], "raw_generated")
        self.assertEqual(results["0"]["syntax"], "ok")
        # raw answers are kept, accepted units/ stays empty (no sandbox ran)
        self.assertTrue((self.out / ROW["id"] / "raw_units" / "0000_00.py").exists())
        self.assertFalse((self.out / ROW["id"] / "units").exists())
        summary = {r["unit_id"]: r for r in
                   __import__("json").loads((self.out / ROW["id"] / "records_summary.json").read_text())}
        self.assertEqual(summary["0"]["status"], "raw_generated")
        self.assertEqual(summary["0"]["syntax"], "ok")

    def test_raw_only_still_rejects_pending(self):
        self.api.raw_mode = True
        self.api.pending_unit = "2"
        batch = Batch(self.out, self.api, CONFIG, "digest", raw_only=True)
        with self.assertRaises(RuntimeError):
            batch.run([ROW])
