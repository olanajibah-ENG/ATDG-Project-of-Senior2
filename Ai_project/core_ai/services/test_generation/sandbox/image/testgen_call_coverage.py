"""Export pytest-cov call-phase line evidence for one isolated integration record."""

import hashlib
import json
import os
import re
from pathlib import Path

from coverage import CoverageData


def pytest_sessionfinish(session):
    source = Path("/workspace/src").resolve()
    workspace = Path("/workspace").resolve()
    test_file = (workspace / os.environ["TESTGEN_EVIDENCE_TEST_PATH"]).resolve()
    evidence = json.loads(os.environ["TESTGEN_EVIDENCE_RUN"])
    data = CoverageData(basename=os.environ["COVERAGE_FILE"])
    data.read()
    # pytest-cov's test contexts end in |setup, |run or |teardown.
    # Restrict evidence to test functions collected from the isolated generated file.
    contexts = set()
    for item in session.items:
        if Path(item.path).resolve() == test_file:
            contexts.add(f"{item.nodeid}|run")
    data.set_query_contexts([r"\A" + re.escape(context) + r"\Z" for context in sorted(contexts)] or [r"(?!)"])

    files = {}
    for filename in sorted(data.measured_files()):
        path = Path(filename).resolve()
        if path.is_relative_to(source):
            lines = sorted(data.lines(filename) or ())
            if lines:
                files[path.relative_to(source).as_posix()] = lines
    evidence.update(
        schema_version=1,
        test_sha256=hashlib.sha256(test_file.read_bytes()).hexdigest(),
        files=files,
    )
    Path("/out/integration-call-lines.json").write_text(json.dumps(evidence), encoding="utf-8")
