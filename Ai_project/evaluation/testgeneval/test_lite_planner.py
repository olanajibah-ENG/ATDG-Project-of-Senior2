"""Run with Django dependencies. Does not connect to UPM, Mongo or OpenRouter."""
import unittest
from datetime import datetime


class PlannerTests(unittest.TestCase):
    def test_generated_record_resumes_without_model_request(self):
        from core_ai.services.test_generation.records import InMemoryRecordRepo
        from core_ai.services.test_generation.generation import create_records
        records = InMemoryRecordRepo()
        records.create_many([dict(job_id="old", unit_id="m.py::a", status="generated",
                                  record_id="prior", test_code="def test_a(): pass")])
        units = [dict(id="m.py::"+name, file="m.py") for name in ("a", "b")]
        create_records(dict(job_id="new", lite_previous="old", lite_units=[u["id"] for u in units],
                            plan=dict(units=units), levels=["unit"]), records)
        self.assertEqual(records.next_pending("new", "unit")["unit_id"], "m.py::b")
        self.assertEqual(records.next_generated("new")["test_code"], "def test_a(): pass")

    def test_scoped_plan_and_replay(self):
        from core_ai.services.test_generation.repo import InMemoryJobRepo, new_job
        from core_ai.services.test_generation.readers import InMemoryAnalysisReader
        from core_ai.services.test_generation.records import InMemoryRecordRepo
        from core_ai.services.test_generation.runner import run_pass
        from core_ai.language_processors.python_processor import PythonProcessor

        reader = InMemoryAnalysisReader()
        jobs, records = InMemoryJobRepo(), InMemoryRecordRepo()
        p = PythonProcessor()
        tree = p.parse_source_code("def a(x):\n    return x+1\n\ndef b(x):\n    return x-1\n")
        data = p.generate_class_diagram_data(tree, p.extract_features(tree))
        reader.add_file("f", "m.py", analysis={"class_diagram_data": data})
        reader.add_version("p", 1, ["f"])
        job = new_job(user_id="1", project_id="p", version_number=1, paths=[], levels=["unit"],
                      files=reader.files_of_version("p", 1))
        job.update(lite_units=["m.py::b"], idempotency_key="row:0:1")
        current, created = jobs.create_or_replay(job)
        self.assertTrue(created)
        replay, created = jobs.create_or_replay(dict(job, job_id="other"))
        self.assertFalse(created)
        self.assertEqual(current["job_id"], replay["job_id"])
        run_pass(job["job_id"], jobs, reader, self.fail, datetime.utcnow(),
                 then_generate=True, record_repo=records)
        self.assertEqual([r["unit_id"] for r in records.list(job["job_id"])], ["m.py::b"])
