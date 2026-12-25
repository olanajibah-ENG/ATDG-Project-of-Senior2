"""Lightweight tests for the Lite hand-off pipeline (no LLM, no Docker).

Run from the repository root:
    python -m unittest tgeval_lite.test_lite_eval -v
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import handoff
import lite_common
import merge_unit_tests
import make_batch
import make_predictions
import record_eval_result


class HarnessImageTests(unittest.TestCase):
    def test_testbed_image(self):
        self.assertEqual(
            lite_common.harness_image("sympy/sympy", "1.8", "sympy__sympy-20442"),
            "kdjain/swe-bench-sympy_sympy-testbed:1.8")

    def test_instance_image_for_sklearn(self):
        self.assertEqual(
            lite_common.harness_image("scikit-learn/scikit-learn", "0.20", "scikit-learn__scikit-learn-10508"),
            "kdjain/swe-bench-scikit-learn_scikit-learn-instance:scikit-learn__scikit-learn-10508")


class MakeBatchTests(unittest.TestCase):
    def test_batch_meta_and_image(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            inp = td / "input.json"
            inp.write_text(json.dumps([{
                "id": "sympy__sympy-1-1", "repo": "sympy/sympy", "version": "1.9",
                "code_file": "sympy/x.py", "code_src": "def f():\n    return 1\n",
            }]), encoding="utf-8")
            pq = td / "data.parquet"
            import pandas as pd
            pd.DataFrame([{
                "id": "sympy__sympy-1-1", "instance_id": "sympy__sympy-1",
                "repo": "sympy/sympy", "version": "1.9", "base_commit": "abc",
            }]).to_parquet(pq)
            out = td / "batch"
            with mock.patch.object(sys, "argv", ["make_batch", "--input", str(inp),
                    "--parquet", str(pq), "--out", str(out)]):
                make_batch.main()
            doc = json.loads((out / "batch.json").read_text())
            self.assertEqual(doc["files"], [{"dir": "sympy__sympy-1-1"}])
            meta = json.loads((out / "sympy__sympy-1-1" / "meta.json").read_text())
            self.assertEqual(meta["version"], "1.9")
            self.assertIsInstance(meta["version"], str)
            self.assertEqual(meta["image"], "kdjain/swe-bench-sympy_sympy-testbed:1.9")


class PredictionsTests(unittest.TestCase):
    def _fixture(self, td):
        td = Path(td)
        merged = td / "merged"
        d = merged / "row1"
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps({
            "id": "sympy__sympy-1-1", "instance_id": "sympy__sympy-1",
            "repo": "sympy/sympy", "version": "1.9", "image": "img",
        }))
        (d / "merged_test.py").write_text("def test_a():\n    assert True\n")
        pq = td / "data.parquet"
        import pandas as pd
        pd.DataFrame([{
            "id": "sympy__sympy-1-1", "instance_id": "sympy__sympy-1",
            "repo": "sympy/sympy", "version": "1.9", "base_commit": "abc",
            "patch": "p", "test_patch": "tp", "test_file": "t.py",
            "code_file": "c.py", "preds_context": {"last": "x"},
            "baseline_covs": {"c": 1}, "code_src": "s", "test_src": "g",
        }]).to_parquet(pq)
        return merged, pq

    def test_predictions_contract(self):
        with tempfile.TemporaryDirectory() as td:
            merged, pq = self._fixture(td)
            out = Path(td) / "eval_in"
            with mock.patch.object(sys, "argv", ["make_predictions", "--parquet", str(pq),
                    "--merged-root", str(merged), "--model", "m", "--arm", "gold",
                    "--out-dir", str(out)]):
                make_predictions.main()
            pred = json.loads((out / "predictions.jsonl").read_text().splitlines()[0])
            self.assertEqual(pred["model_name_or_path"], "m")
            self.assertEqual(pred["preds"]["full"], ["def test_a():\n    assert True\n"])
            self.assertEqual(pred["image"], "kdjain/swe-bench-sympy_sympy-testbed:1.9")
            task = json.loads((out / "tasks.json").read_text())[0]
            for k in ("repo", "version", "base_commit", "preds_context", "test_patch",
                      "test_file", "code_file", "patch"):
                self.assertIn(k, task)
            self.assertNotIn("code_src", task)


class RecordEvalResultTests(unittest.TestCase):
    LOG_PASS = (">>>>> Tests config full pred\nTestsTime: 1.0\n\n"
                ">>>>> All Tests Passed\nCoverageLOG: 55.5%\n"
                ">>>>> Unfiltered Tests Passed\nMutationLOG: 12.3%\n")
    LOG_FAIL = (">>>>> Tests config full pred\nTestsTime: 2.0\n\n"
                ">>>>> Some Tests Failed\n>>>>> Unfiltered Tests Failed\n")

    def _run(self, td, log_text):
        td = Path(td)
        logs = td / "logs"
        logs.mkdir()
        if log_text is not None:
            (logs / "row1.m.full.eval.log").write_text(log_text, encoding="utf-8")
        preds = td / "preds.jsonl"
        preds.write_text(json.dumps({
            "id": "row1", "instance_id": "row1", "model_name_or_path": "m",
            "preds": {"full": ["x"]},
        }) + "\n", encoding="utf-8")
        out = td / "results.jsonl"
        with mock.patch.object(sys, "argv", ["record_eval_result", "--logs", str(logs),
                "--predictions", str(preds), "--model", "m", "--arm", "gold",
                "--image", "img", "--out", str(out)]):
            record_eval_result.main()
        return json.loads(out.read_text().splitlines()[0])

    def test_pass_log(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._run(td, self.LOG_PASS)
            self.assertEqual(r["status"], "ok")
            self.assertEqual((r["any_pass"], r["all_pass"], r["compiled"]), (1, 1, 1))
            self.assertAlmostEqual(r["coverage"], 0.555)
            self.assertAlmostEqual(r["mutation"], 0.123)

    def test_fail_log(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._run(td, self.LOG_FAIL)
            self.assertEqual(r["status"], "ok")
            self.assertEqual((r["any_pass"], r["all_pass"]), (0, 0))
            self.assertEqual(r["error_bucket"], "failed")

    def test_missing_log(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._run(td, None)
            self.assertEqual(r["status"], "no_log")
            self.assertEqual(r["error_bucket"], "no_log")


class HandoffPreGenerationTests(unittest.TestCase):
    """pack()/verify() on a bundle that has chunk manifests but no run_state."""

    def _fixture(self, td):
        td = Path(td)
        batch = td / "batch"
        results = td / "results"
        (batch / "row1").mkdir(parents=True)
        (results / "row1").mkdir(parents=True)
        (batch / "batch.json").write_text(json.dumps({"files": [{"dir": "row1"}]}))
        (batch / "row1" / "meta.json").write_text(json.dumps({
            "id": "row1", "instance_id": "row1", "repo": "r/r", "version": "1.0",
            "image": "img", "base_commit": "b", "code_file": "c.py",
        }))
        manifest = {"chunk_count": 2, "unit_count": 6, "no_output_reason": None,
                    "chunks": [{"index": 0, "units": ["c.py::a"] * 5},
                               {"index": 1, "units": ["c.py::a"]}]}
        # units must be unique inside a manifest
        manifest["chunks"] = [
            {"index": 0, "units": [f"c.py::u{i}" for i in range(5)]},
            {"index": 1, "units": ["c.py::u5"]},
        ]
        (results / "row1" / "chunk_manifest.json").write_text(json.dumps(manifest))
        expected = {"unit_prompt": "unit-v5", "eval_tag": "tag"}
        (td / "expected.json").write_text(json.dumps(expected))
        (td / "batches.json").write_text(json.dumps({"oversize_ids": ["row1"]}))
        return batch, results, expected

    def test_pack_verify_gold_with_chunking(self):
        with tempfile.TemporaryDirectory() as td:
            batch, results, expected = self._fixture(td)
            out = Path(td) / "out"
            root, tar, n = handoff.pack(results, batch, out, "lbl", expected,
                                        oversize_ids=["row1"], allow_chunked_oversize=True)
            self.assertTrue((root / "rows" / "row1" / "chunk_manifest.json").exists())
            problems = handoff.verify(root, expected, ["row1"], allow_chunked_oversize=True, arm="gold")
            self.assertEqual(problems, [])
            doc = json.loads((root / "HANDOFF.json").read_text())
            self.assertEqual(doc["rows"][0]["chunk_count"], 2)
            self.assertIn("row1", doc["chunked_oversize_ids"])

    def test_verify_rejects_oversize_without_chunks(self):
        with tempfile.TemporaryDirectory() as td:
            batch, results, expected = self._fixture(td)
            (results / "row1" / "chunk_manifest.json").unlink()
            out = Path(td) / "out"
            root, _, _ = handoff.pack(results, batch, out, "lbl", expected,
                                      oversize_ids=["row1"], allow_chunked_oversize=True)
            problems = handoff.verify(root, expected, ["row1"], allow_chunked_oversize=True, arm="gold")
            self.assertTrue(any("oversize" in p for p in problems))


class MergeUnitTests(unittest.TestCase):
    def _row(self, td):
        row = Path(td) / "results" / "row1"
        (row / "units").mkdir(parents=True)
        (row / "raw_units").mkdir()
        (row / "units" / "0000_a.py").write_text(
            "# unit: c.py::a\nimport os\n\ndef test_a1():\n    assert True\n", encoding="utf-8")
        (row / "units" / "0000_b.py").write_text(
            "# unit: c.py::b\ndef test_b1():\n    assert 1\n", encoding="utf-8")
        (row / "raw_units" / "0000_a.py").write_text(
            "prose\n```python\ndef test_ra():\n    assert True\n```\n", encoding="utf-8")
        (row / "raw_units" / "0000_b.py").write_text("def broken(:\n", encoding="utf-8")
        return row

    def test_ready_merges_all_units(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td)
            out = merge_unit_tests.merge_arm(row, "ready", Path(td) / "results" / "merged_ready")
            rep = json.loads((out / "merge_report.json").read_text())
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["units"], 2)
            self.assertEqual(rep["tests"]["test_a1"], "c.py::a")
            import ast
            ast.parse((out / "merged_test.py").read_text(encoding="utf-8"))

    def test_raw_skips_unparsable_but_stays_ok(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td)
            out = merge_unit_tests.merge_arm(row, "raw", Path(td) / "results" / "merged_raw")
            rep = json.loads((out / "merge_report.json").read_text())
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["units"], 1)
            self.assertTrue(any("syntax error" in p for p in rep["problems"]))

    def test_ready_fails_on_duplicate_names(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td)
            (row / "units" / "0000_c.py").write_text(
                "# unit: c.py::c\ndef test_a1():\n    assert False\n", encoding="utf-8")
            out = merge_unit_tests.merge_arm(row, "ready", Path(td) / "results" / "merged_ready")
            rep = json.loads((out / "merge_report.json").read_text())
            self.assertFalse(rep["ok"])
            self.assertTrue(any("duplicate" in p for p in rep["problems"]))


if __name__ == "__main__":
    unittest.main()
