from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from devobs.ci_evidence.cli import main

FIXTURES = Path(__file__).parent / "fixtures" / "evidence"


class HistoryCliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = self.folder / "explicit history.db"

    def run_command(self, operation, *args):
        out, err = StringIO(), StringIO()
        code = main(["history", operation, "--store", str(self.store), *map(str, args)], stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def json_result(self, operation, *args):
        code, data, err = self.run_command(operation, *args)
        self.assertEqual(code, 0, err)
        return json.loads(data)

    def test_synthetic_sequence_reopens_and_reports_are_byte_identical(self):
        self.json_result("init")
        identifiers = []
        for fixture in ("baseline", "regression", "recovery"):
            path = FIXTURES / f"history_{fixture}.json"
            first = self.json_result("ingest", path, "--workflow", "CI")
            again = self.json_result("ingest", path, "--workflow", "CI")
            self.assertEqual(again["duplicates"], 1)
            self.assertEqual(first["snapshot_ids"], again["snapshot_ids"])
            identifiers.extend(first["snapshot_ids"])
        result = self.json_result("list", "--repository", "example/engineering-memory")
        self.assertEqual([snap["snapshot_id"] for snap in result["snapshots"]], identifiers[::-1])
        shown = self.json_result("show", identifiers[0])
        self.assertEqual(len(shown["snapshot"]["evidence_records"]), 2)
        comparison = self.json_result("compare", *identifiers[:2])
        self.assertEqual((comparison["transition_counts"]["REGRESSION"], comparison["transition_counts"]["MISSING"]),
                         (1, 1))
        report = self.json_result("trends", *identifiers)
        self.assertEqual(report["transition_counts"]["RECOVERY"], 1)
        self.assertEqual(report["observation_counts"][0]["total"], 5)
        for fmt in ("json", "markdown"):
            a = self.run_command("trends", *identifiers, "--format", fmt)
            b = self.run_command("trends", *identifiers, "--format", fmt)
            self.assertEqual(a[0], 0, a[2])
            self.assertEqual(a[1], b[1])
        self.assertIn("REGRESSION", self.run_command("compare", *identifiers[:2], "--format", "markdown")[1])

    def test_output_and_storage_failure_statuses(self):
        self.assertEqual(self.run_command("list")[0], 6)
        self.assertFalse(self.store.exists())
        self.json_result("init")
        self.assertEqual(self.run_command("init")[0], 6)
        self.assertEqual(self.run_command("ingest", self.folder / "absent.json")[0], 3)
        version = self.folder / "version.json"
        version.write_text('{"schema_version":2,"records":[],"diagnostics":[]}', encoding="utf-8")
        self.assertEqual(self.run_command("ingest", version)[0], 8)
        self.assertEqual(self.run_command("list", "--limit", 0)[0], 2)
        output = self.folder / "existing.json"
        output.write_text("preserve this output", encoding="utf-8")
        self.assertEqual(self.run_command("list", "--output", output)[0], 4)
        self.assertEqual(output.read_text(encoding="utf-8"), "preserve this output")

    def test_incomplete_and_conflict_records_are_retained(self):
        self.json_result("init")
        initial = self.json_result("ingest", FIXTURES / "history_baseline.json", "--workflow", "CI")
        other = self.json_result("ingest", FIXTURES / "history_conflict.json", "--workflow", "CI")
        self.assertEqual(other["status"], "CONFLICT")
        shown = self.json_result("show", *initial["snapshot_ids"])
        self.assertEqual(len(shown["historical_conflicts"]), 1)
        incomplete = self.json_result("ingest", FIXTURES / "history_incomplete.json", "--workflow", "CI")
        snap = self.json_result("show", *incomplete["snapshot_ids"])["snapshot"]
        self.assertEqual(snap["diagnostics"][0]["code"], "partial_github_jobs")
        pair = self.json_result("compare", *initial["snapshot_ids"], *incomplete["snapshot_ids"])
        self.assertEqual(pair["transition_counts"]["CONFLICT"], 1)
        self.assertEqual(pair["transition_counts"]["MISSING"], 1)
