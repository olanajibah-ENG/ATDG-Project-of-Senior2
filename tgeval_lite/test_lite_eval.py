"""Lightweight tests for the Lite hand-off pipeline (no LLM, no Docker).

Run from the repository root:
    python -m unittest tgeval_lite.test_lite_eval -v
"""
import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import handoff
import lite_common
import map_failures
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
    """Spec 02: manifest ordering, dedup/rename, per-unit + merged gates."""

    def _row(self, td, units=None, raw=None, manifest=None, summary=None):
        """units/raw: {unit_id: filename->text}? Simpler: {filename: text}.
        manifest: chunk unit-id lists; summary: {unit_id: file}."""
        row = Path(td) / "results" / "row1"
        for arm, src in (("units", units or {}), ("raw_units", raw or {})):
            if src:
                d = row / arm
                d.mkdir(parents=True, exist_ok=True)
                for name, text in src.items():
                    (d / name).write_text(text, encoding="utf-8")
        row.mkdir(parents=True, exist_ok=True)
        if manifest is not None:
            (row / "chunk_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        if summary is not None:
            (row / "records_summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return row

    @staticmethod
    def _manifest(*chunks):
        return {"chunk_count": len(chunks), "unit_count": sum(len(c) for c in chunks),
                "no_output_reason": None,
                "chunks": [{"index": i, "units": c} for i, c in enumerate(chunks)]}

    def _merge(self, row, arm, td):
        out = merge_unit_tests.merge_arm(row, arm, Path(td) / "results" / f"merged_{arm}")
        return out, json.loads((out / "merge_report.json").read_text())

    def test_ready_merges_all_units_in_manifest_order(self):
        with tempfile.TemporaryDirectory() as td:
            # filenames deliberately reverse manifest order
            row = self._row(td,
                units={"0001_01.py": "# unit: c.py::b\ndef test_b():\n    assert 1\n",
                       "0000_00.py": "# unit: c.py::a\ndef test_a():\n    assert True\n"},
                manifest=self._manifest(["c.py::a"], ["c.py::b"]),
                summary=[{"unit_id": "c.py::a", "file": "0000_00.py"},
                         {"unit_id": "c.py::b", "file": "0001_01.py"}])
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["units_count"], 2)
            merged = (out / "merged_test.py").read_text()
            self.assertLess(merged.index("test_a"), merged.index("test_b"))

    def test_duplicate_names_across_chunks_are_renamed(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\ndef helper():\n    return 1\n\ndef test_a():\n    assert helper() == 1\n",
                       "0000_01.py": "# unit: c.py::b\ndef helper():\n    return 2\n\ndef test_b():\n    assert helper() == 2\n"},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            merged = (out / "merged_test.py").read_text()
            self.assertIn("def helper__lite", merged)
            self.assertIn("helper__lite", rep["renames"]["c.py::b"] and merged)
            # second unit's references point at its own renamed helper
            self.assertIn("assert helper__lite1() == 2", merged)
            ast.parse(merged)

    def test_identical_definitions_are_dropped(self):
        with tempfile.TemporaryDirectory() as td:
            dup = "def test_shared():\n    assert True\n"
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\n" + dup,
                       "0000_01.py": "# unit: c.py::b\n" + dup + "\ndef test_b():\n    assert 1\n"},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            merged = (out / "merged_test.py").read_text()
            self.assertEqual(merged.count("def test_shared"), 1)
            self.assertGreaterEqual(rep["units_deduped"], 1)

    def test_import_conflict_uses_alias(self):
        with tempfile.TemporaryDirectory() as td:
            # both units bind `np` to different modules -> second gets an alias
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\nimport numpy as np\n\ndef test_a():\n    assert np\n",
                       "0000_01.py": "# unit: c.py::b\nimport pandas as np\n\ndef test_b():\n    assert np\n"},
                manifest=self._manifest(["c.py::a"], ["c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            merged = (out / "merged_test.py").read_text()
            self.assertIn("import pandas as np__lite1", merged)
            self.assertIn("assert np__lite1", merged)
            self.assertIn("assert np\n", merged)  # first unit untouched

    def test_identical_imports_are_deduplicated(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\nimport os\n\ndef test_a():\n    assert os.sep\n",
                       "0000_01.py": "# unit: c.py::b\nimport os\n\ndef test_b():\n    assert os.sep\n"},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            merged = (out / "merged_test.py").read_text()
            self.assertEqual(merged.count("import os"), 1)
            self.assertTrue(rep["ok"])

    def test_dotted_import_collision_uses_import_dunder(self):
        with tempfile.TemporaryDirectory() as td:
            # `a` is bound to a non-package object first, then a dotted import
            # of package `a.b` would clobber it -> __import__ rewrite expected
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\na = 42\n\ndef test_a():\n    assert a == 42\n",
                       "0000_01.py": "# unit: c.py::b\nimport a.b\n\ndef test_b():\n    assert a.b\n"},
                manifest=self._manifest(["c.py::a"], ["c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            merged = (out / "merged_test.py").read_text()
            self.assertIn("__import__('a.b')", merged)
            ast.parse(merged)

    def test_renamed_fixture_updates_same_unit_params(self):
        with tempfile.TemporaryDirectory() as td:
            fx = ("import pytest\n\n@pytest.fixture\ndef data():\n    return %s\n\n"
                  "def test_%s(data):\n    assert data == %s\n")
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\n" + fx % ("1", "a", "1"),
                       "0000_01.py": "# unit: c.py::b\n" + fx % ("2", "b", "2")},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            merged = (out / "merged_test.py").read_text()
            self.assertIn("def data__lite1():", merged)
            self.assertIn("def test_b(data__lite1):", merged)
            self.assertIn("def test_a(data):", merged)  # first unit untouched

    def test_syntax_error_unit_is_excluded_row_survives(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\ndef broken(:\n",
                       "0000_01.py": "# unit: c.py::b\ndef test_b():\n    assert True\n"},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["units_included"], 1)
            self.assertEqual(rep["units_excluded"], 1)
            self.assertEqual(rep["units_count"], 2)
            self.assertTrue(any("syntax error" in p for p in rep["problems"]))

    def test_missing_unit_is_excluded(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\ndef test_a():\n    assert True\n"},
                manifest=self._manifest(["c.py::a", "c.py::gone"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["units_excluded"], 1)
            self.assertTrue(any("missing unit output" in p for p in rep["problems"]))

    def test_empty_row_reports_ok_without_merged_file(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td, units={},
                manifest={"chunk_count": 0, "unit_count": 0,
                          "no_output_reason": "no_eligible_units", "chunks": []})
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            self.assertTrue(rep["empty"])
            self.assertFalse((out / "merged_test.py").exists())

    def test_future_imports_hoisted(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\nfrom __future__ import annotations\n\ndef test_a() -> int:\n    return 1\n",
                       "0000_01.py": "# unit: c.py::b\nimport os\n\ndef test_b():\n    assert os.sep\n"},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            merged = (out / "merged_test.py").read_text()
            self.assertTrue(rep["ok"])
            self.assertLess(merged.index("from __future__"), merged.index("import os"))
            self.assertEqual(merged.count("from __future__"), 1)

    def test_determinism(self):
        with tempfile.TemporaryDirectory() as td:
            units = {f"0000_{i:02d}.py": f"# unit: c.py::u{i}\ndef test_{i}():\n    assert {i}\n"
                     for i in range(4)}
            units["0000_02.py"] += "def helper():\n    return 1\n"
            units["0000_03.py"] += "def helper():\n    return 2\n\ndef test_uses():\n    assert helper() == 2\n"
            manifest = self._manifest([f"c.py::u{i}" for i in range(4)])
            row1 = self._row(Path(td) / "a", units=dict(units), manifest=manifest)
            row2 = self._row(Path(td) / "b", units=dict(units), manifest=manifest)
            o1, _ = self._merge(row1, "ready", Path(td) / "a")
            o2, _ = self._merge(row2, "ready", Path(td) / "b")
            self.assertEqual((o1 / "merged_test.py").read_bytes(),
                             (o2 / "merged_test.py").read_bytes())

    def test_raw_arm_reads_raw_units_and_strips_fences(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                raw={"0000_00.py": "here is the test\n```python\ndef test_ra():\n    assert True\n```\n",
                     "0000_01.py": "def broken(:\n"},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "raw", td)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["units_included"], 1)
            self.assertIn("def test_ra", (out / "merged_test.py").read_text())

    def test_merged_raw_passes_verify_and_make_predictions(self):
        """End-to-end: merge -> handoff.pack -> verify --arm raw -> export -> predictions."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            td = Path(td)
            row = self._row(td,
                raw={"0000_00.py": "```python\ndef test_ra():\n    assert True\n```\n"},
                manifest=self._manifest(["c.py::a"]))
            results = td / "results"
            merge_unit_tests.merge_arm(row, "raw", results / "merged_raw")

            batch = td / "batch"
            (batch / "row1").mkdir(parents=True)
            (batch / "batch.json").write_text(json.dumps({"files": [{"dir": "row1"}]}))
            (batch / "row1" / "meta.json").write_text(json.dumps({
                "id": "row1", "instance_id": "row1", "repo": "r/r", "version": "1.0",
                "image": "img", "base_commit": "b", "code_file": "c.py",
            }))
            expected = {"unit_prompt": "unit-v5", "eval_tag": "tag"}
            (td / "expected.json").write_text(json.dumps(expected))
            root, _, _ = handoff.pack(results, batch, td / "out", "lbl", expected,
                                      oversize_ids=[], allow_chunked_oversize=True)
            problems = handoff.verify(root, expected, [], allow_chunked_oversize=True, arm="raw")
            self.assertEqual(problems, [])

            exported = td / "exported"
            n = handoff.export_arm(root, "raw", exported)
            self.assertEqual(n, 1)
            self.assertTrue((exported / "row1" / "merged_test.py").exists())

            pq = td / "data.parquet"
            import pandas as pd
            pd.DataFrame([{
                "id": "row1", "instance_id": "row1", "repo": "r/r", "version": "1.0",
                "base_commit": "b", "patch": "p", "test_patch": "tp", "test_file": "t.py",
                "code_file": "c.py", "preds_context": {"k": "v"}, "baseline_covs": {"c": 1},
                "code_src": "s", "test_src": "g",
            }]).to_parquet(pq)
            eval_in = td / "eval_in"
            with mock.patch.object(sys, "argv", ["make_predictions", "--parquet", str(pq),
                    "--merged-root", str(exported), "--model", "m", "--arm", "raw",
                    "--out-dir", str(eval_in)]):
                make_predictions.main()
            pred = json.loads((eval_in / "predictions.jsonl").read_text().splitlines()[0])
            self.assertIn("def test_ra", pred["preds"]["full"][0])

    def test_unit_source_map_links_final_names_to_units(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\nclass TestA:\n    def test_m(self):\n        assert True\n\ndef test_a():\n    assert True\n",
                       "0000_01.py": "# unit: c.py::b\ndef helper():\n    return 1\n\ndef test_b():\n    assert helper() == 1\n"},
                manifest=self._manifest(["c.py::a"], ["c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            smap = rep["unit_source_map"]
            self.assertEqual(smap["test_a"]["unit_id"], "c.py::a")
            self.assertEqual(smap["TestA"]["unit_id"], "c.py::a")
            self.assertEqual(smap["TestA::test_m"]["unit_id"], "c.py::a")
            self.assertEqual(smap["test_b"]["unit_id"], "c.py::b")
            self.assertEqual(smap["test_b"]["file"], "0000_01.py")
            self.assertEqual(len(smap["test_b"]["lines"]), 2)
            self.assertIn("c.py::a", rep["unit_line_ranges"])
            # line numbers point into the real merged file
            merged = (out / "merged_test.py").read_text().splitlines()
            s, e = smap["test_b"]["lines"]
            self.assertIn("def test_b", merged[s - 1])

    def test_unit_source_map_records_renames(self):
        with tempfile.TemporaryDirectory() as td:
            row = self._row(td,
                units={"0000_00.py": "# unit: c.py::a\ndef dup():\n    return 1\n\ndef test_a():\n    assert dup() == 1\n",
                       "0000_01.py": "# unit: c.py::b\ndef dup():\n    return 2\n\ndef test_b():\n    assert dup() == 2\n"},
                manifest=self._manifest(["c.py::a", "c.py::b"]))
            out, rep = self._merge(row, "ready", td)
            self.assertTrue(rep["ok"])
            smap = rep["unit_source_map"]
            self.assertIn("dup__lite1", smap)
            self.assertEqual(smap["dup__lite1"]["renamed_from"], "dup")
            self.assertEqual(smap["dup__lite1"]["unit_id"], "c.py::b")
            self.assertNotIn("renamed_from", smap["dup"])


class MapFailuresTests(unittest.TestCase):
    """map_failures.py: Actions eval logs -> failures_by_unit.json."""

    LOG = """>>>>> Tests config full pred
============================= test session starts ==============================
collected 2 items

________________________________ test_a ________________________________
merged_test.py:5: in test_a
    assert False
E   AssertionError: assert False
=========================== short test summary info ============================
FAILED merged_test.py::test_a - AssertionError: assert False
>>>>> Some Tests Failed
"""

    def _setup(self, td, report=None, log=None, results=None):
        root = Path(td)
        row = root / "merged_raw" / "row1"
        row.mkdir(parents=True)
        (row / "merge_report.json").write_text(json.dumps(report or {
            "ok": True, "units_excluded": 0,
            "tests": {"test_a": "u.py::a", "test_b": "u.py::b"},
            "unit_source_map": {
                "test_a": {"unit_id": "u.py::a", "file": "0000_00.py", "lines": [3, 6]},
                "test_b": {"unit_id": "u.py::b", "file": "0000_01.py", "lines": [8, 11]},
            }}), encoding="utf-8")
        logs = root / "logs"
        logs.mkdir()
        if log is not None:
            (logs / "row1.m.full.eval.log").write_text(log, encoding="utf-8")
        res = root / "results"
        res.mkdir()
        if results is not None:
            (res / "results_0.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in results), encoding="utf-8")
        return root

    def test_failed_test_maps_to_unit(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._setup(td, log=self.LOG)
            data = map_failures.build(root / "merged_raw", root / "logs")
            row = data["rows"]["row1"]
            self.assertEqual(len(row["failures"]), 1)
            f = row["failures"][0]
            self.assertEqual(f["unit_id"], "u.py::a")
            self.assertEqual(f["error_type"], "AssertionError")
            self.assertEqual(f["classification"], "code_failure")
            self.assertEqual(row["row_classification"], "code_failure")

    def test_class_method_nodeid_maps(self):
        log = self.LOG.replace("test_a", "TestA::test_m").replace(
            "u.py::a", "u.py::a")
        with tempfile.TemporaryDirectory() as td:
            report = {"ok": True, "tests": {},
                      "unit_source_map": {"TestA::test_m": {"unit_id": "u.py::a",
                                                            "file": "f.py", "lines": [1, 4]}}}
            root = self._setup(td, report=report, log=log)
            data = map_failures.build(root / "merged_raw", root / "logs")
            f = data["rows"]["row1"]["failures"][0]
            self.assertEqual(f["unit_id"], "u.py::a")

    def test_missing_log_is_no_log(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._setup(td, log=None)
            data = map_failures.build(root / "merged_raw", root / "logs")
            self.assertEqual(data["rows"]["row1"]["row_classification"], "no_log")

    def test_parse_error_and_timeout_classes(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._setup(td, log="patch failed\nEvaluation failed\n")
            data = map_failures.build(root / "merged_raw", root / "logs")
            self.assertEqual(data["rows"]["row1"]["row_classification"], "parse_error")
        with tempfile.TemporaryDirectory() as td:
            root = self._setup(td, log=">>>>> Tests config full pred\nFAILED m.py::test_a\n"
                                      "_____ test_a _____\nE   Timeout: >30s\n")
            data = map_failures.build(root / "merged_raw", root / "logs")
            self.assertEqual(data["rows"]["row1"]["failures"][0]["classification"],
                             "timeout")

    def test_unmapped_test_is_reported_not_dropped(self):
        log = "Tests config full pred\nFAILED row1.m.full.eval.log::test_unknown - boom\n"
        with tempfile.TemporaryDirectory() as td:
            root = self._setup(td, log=log)
            data = map_failures.build(root / "merged_raw", root / "logs")
            row = data["rows"]["row1"]
            self.assertEqual(len(row["failures"]), 0)
            self.assertEqual(len(row["unmapped_tests"]), 1)
            self.assertIsNone(row["unmapped_tests"][0]["unit_id"])

    def test_results_jsonl_supplies_row_status(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._setup(td, log=self.LOG,
                               results=[{"id": "row1", "status": "ok",
                                         "error_bucket": "failed", "image": "img"}])
            data = map_failures.build(root / "merged_raw", root / "logs",
                                      results_dir=root / "results")
            row = data["rows"]["row1"]
            self.assertEqual(row["status"], "ok")
            self.assertEqual(row["error_bucket"], "failed")
            self.assertEqual(row["image"], "img")


if __name__ == "__main__":
    unittest.main()
