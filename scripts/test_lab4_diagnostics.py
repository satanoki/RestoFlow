import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from runpy import run_path
from unittest.mock import patch

from lab4_artifacts import write_coverage_artifacts
from lab4_diagnostics import compare_findings, scanner_report


class DiagnosticGateTests(unittest.TestCase):
    def setUp(self):
        local = Path(__file__).resolve().parents[1] / ".local-compose"
        local.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=local)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "backend/restaurant/example.py"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("# Fixture marker\nvalue = []\n", encoding="utf-8")
        self.finding = {
            "filename": str(self.source), "code": "RUF012", "name": "mutable-class-default",
            "severity": "error", "message": "Mutable default value for class attribute",
            "location": {"row": 2, "column": 9}, "end_location": {"row": 2, "column": 11},
        }

    def reviewed(self, tool, findings):
        return {"reasons": {"fixture": "Reviewed fixture"}, tool: [
            {**finding, "reason": "fixture"} for finding in findings
        ]}

    def test_exact_finding_matches_and_changed_context_fails(self):
        actual = scanner_report(self.root, "ruff", [self.finding], 1)
        reviewed = self.reviewed("ruff", actual)
        self.assertEqual(compare_findings(reviewed, "ruff", actual)["matched"], actual)
        self.source.write_text("# Changed marker\nvalue = []\n", encoding="utf-8")
        changed = scanner_report(self.root, "ruff", [self.finding], 1)
        result = compare_findings(reviewed, "ruff", changed)
        self.assertEqual(result["unreviewed"], changed)
        self.assertEqual(result["stale"], actual)

    def test_changed_bandit_severity_fails_at_same_count_and_location(self):
        report = {"errors": [], "metrics": {"_totals": {"loc": 2}}, "results": [{
            "filename": "backend\\restaurant\\example.py", "test_id": "B105",
            "test_name": "hardcoded_password_string", "issue_severity": "LOW",
            "issue_confidence": "MEDIUM", "issue_text": "Fixture marker",
            "line_range": [2], "line_number": 2, "col_offset": 0, "end_col_offset": 10,
        }]}
        actual = scanner_report(self.root, "bandit", report, 1)
        reviewed = self.reviewed("bandit", actual)
        report["results"][0]["issue_severity"] = "HIGH"
        changed = scanner_report(self.root, "bandit", report, 1)
        result = compare_findings(reviewed, "bandit", changed)
        self.assertEqual(result["unreviewed"], changed)
        self.assertEqual(result["stale"], actual)
        self.assertNotIn("Fixture marker", json.dumps(result))

    def test_analyzer_errors_and_exit_mismatch_fail(self):
        with self.assertRaises(ValueError):
            scanner_report(self.root, "ruff", [self.finding], 2)
        with self.assertRaises(ValueError):
            scanner_report(self.root, "ruff", [], 1)
        with self.assertRaises(ValueError):
            scanner_report(self.root, "bandit", {"errors": [{"reason": "scan failed"}]}, 1)

    def test_new_and_disappearing_findings_require_review(self):
        reviewed_finding = scanner_report(self.root, "ruff", [self.finding], 1)
        reviewed = self.reviewed("ruff", reviewed_finding)
        extra = {**self.finding, "code": "F401", "name": "unused-import", "message": "Unused fixture import"}
        enlarged = scanner_report(self.root, "ruff", [self.finding, extra], 1)
        self.assertEqual(compare_findings(reviewed, "ruff", enlarged)["unreviewed"][0]["rule"], "F401")
        self.assertEqual(compare_findings(reviewed, "ruff", [])["stale"], reviewed_finding)

    def test_shareable_coverage_excludes_source_and_report_metadata(self):
        metrics = {
            "num_statements": 2, "covered_lines": 2, "missing_lines": 0,
            "num_branches": 0, "covered_branches": 0, "missing_branches": 0, "percent_covered": 100,
        }
        source_report = self.root / "raw.json"
        source_report.write_text(json.dumps({
            "meta": {"private": "Fixture marker"}, "totals": metrics,
            "files": {"backend/restaurant/example.py": {"summary": metrics, "private": "Fixture marker"}},
        }), encoding="utf-8")
        write_coverage_artifacts(self.root, source_report, self.root)
        for name in ("coverage.json", "coverage.html"):
            result = (self.root / name).read_text(encoding="utf-8")
            self.assertIn("backend/restaurant/example.py", result)
            self.assertNotIn("Fixture marker", result)


class TestAndCoverageGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checks = run_path(str(Path(__file__).with_name("check-lab4.py")))

    def setUp(self):
        local = Path(__file__).resolve().parents[1] / ".local-compose"
        local.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=local)
        self.addCleanup(temporary.cleanup)
        self.artifacts = Path(temporary.name)

    def test_tools_interpreter_keeps_the_venv_launcher_path(self):
        executable = self.artifacts / "tools" / "bin" / "python"
        executable.parent.mkdir(parents=True)
        if os.name == "posix":
            executable.symlink_to(sys.executable)
            self.assertTrue(executable.is_symlink())
            self.assertNotEqual(executable.resolve(), executable.absolute())
        relative = os.path.relpath(executable)
        with patch.object(Path, "resolve", side_effect=AssertionError("must preserve the venv launcher")):
            self.assertEqual(self.checks["tools_interpreter"](relative), str(executable.absolute()))

    def test_completed_tests_are_accepted_by_both_reporters(self):
        reports = {
            "unittest": "Ran 2 tests in 0.1s\n\nOK\n",
            "tap": "# tests 2\n# pass 2\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n",
        }
        for reporter, log in reports.items():
            with self.subTest(reporter=reporter):
                (self.artifacts / "tests.log").write_text(log, encoding="utf-8")
                results = {"tests": 0}
                self.checks["require_tests"](self.artifacts, "tests", reporter, results)
                self.assertEqual(results["tests"], 0)

    def test_skipped_and_todo_cases_fail_even_with_a_zero_exit_code(self):
        reports = (
            ("unittest", "Ran 2 tests in 0.1s\n\nOK (skipped=2)\n"),
            ("unittest", "Ran 2 tests in 0.1s\n\nOK (skipped=1)\n"),
            ("tap", "# tests 2\n# pass 0\n# fail 0\n# cancelled 0\n# skipped 2\n# todo 0\n"),
            ("tap", "# tests 2\n# pass 1\n# fail 0\n# cancelled 0\n# skipped 1\n# todo 0\n"),
            ("tap", "# tests 2\n# pass 1\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 1\n"),
        )
        for reporter, log in reports:
            with self.subTest(reporter=reporter, summary=log):
                (self.artifacts / "tests.log").write_text(log, encoding="utf-8")
                results = {"tests": 0}
                self.checks["require_tests"](self.artifacts, "tests", reporter, results)
                self.assertEqual(results["tests"], 1)

    def test_coverage_threshold_compares_counts_without_rounding(self):
        for branches, covered, expected in ((1002, 401, 1), (1000, 400, 0), (1000, 401, 0)):
            with self.subTest(branches=branches, covered=covered):
                (self.artifacts / "coverage.json").write_text(json.dumps({"totals": {
                    "num_statements": 4000,
                    "covered_lines": 2600,
                    "num_branches": branches,
                    "covered_branches": covered,
                    "percent_covered_display": "60.00",
                }}), encoding="utf-8")
                results = {}
                self.checks["require_coverage"](self.artifacts, results)
                self.assertEqual(results["coverage-threshold"], expected)
