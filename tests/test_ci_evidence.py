import copy
from io import StringIO
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from devobs.ci_evidence.adapters import normalize
from devobs.ci_evidence.cli import main
from devobs.ci_evidence.models import EvidenceError, POLICY_FIELDS, validate_record
from devobs.ci_evidence.report import render_markdown, summarize
from devobs.integration_control.security import MAX_DOCUMENT_BYTES, canonical_json


FIXTURES = Path(__file__).parent / "fixtures/ci_evidence"


def fixture(name="github-actions"):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def normalize_fixture(document):
    return normalize(document["source_kind"], document["payload"], provenance=document["provenance"])


def policy(*records):
    return {"schema_version": 1, "required_checks": [
        {key: row[key] for key in POLICY_FIELDS} for row in records
    ]}


class EvidenceTests(unittest.TestCase):
    def test_github_job_metadata_does_not_claim_test_execution(self):
        rows = {row["source_job_id"]: row for row in normalize_fixture(fixture())["records"]}
        row = rows[201]
        self.assertIs(validate_record(row), True)
        self.assertEqual((row["result"], row["source_status"], row["source_conclusion"]),
                         ("PASS", "completed", "success"))
        self.assertEqual((row["source_run_status"], row["source_run_conclusion"]), ("completed", "failure"))
        self.assertEqual((row["duration_ms"], row["observed_at"]), (5000, "2026-01-01T12:00:05Z"))
        self.assertIsNone(rows[202]["duration_ms"])
        self.assertIsNone(rows[202]["observed_at"])
        self.assertEqual(rows[202]["failure_category"], "UNKNOWN")
        report = summarize([normalize_fixture(fixture())])
        self.assertEqual(report["evidence_unit_counts"], {"workflow_job": 3, "browser_observation": 0})
        self.assertNotIn("test_count", report)

    def test_non_success_and_unknown_conclusions_remain_visible(self):
        for status, conclusion, expected in [
            ("completed", "skipped", "SKIPPED"), ("completed", "cancelled", "CANCELLED"),
            ("completed", "action_required", "BLOCKED"), ("in_progress", None, "PENDING"),
            ("completed", None, "UNKNOWN"), ("completed", "future_conclusion", "UNKNOWN"),
            ("completed", "timed_out", "FAIL"), ("future_status", "success", "UNKNOWN"),
            ("queued", "success", "PENDING"),
        ]:
            with self.subTest(status=status, conclusion=conclusion):
                document = fixture()
                document["payload"]["jobs"]["jobs"][0].update(status=status, conclusion=conclusion)
                row = next(row for row in normalize_fixture(document)["records"] if row["source_job_id"] == 201)
                self.assertEqual(row["result"], expected)
                self.assertEqual(row["source_conclusion"], conclusion)

    def test_bad_job_invalidates_whole_batch_and_errors_are_sanitized(self):
        for mutation in ({"id": True}, {"head_sha": "b" * 40}, {"run_attempt": 2},
                         {"run_id": 103}, {"completed_at": "2025-01-01T00:00:00Z"},
                         {"name": "<script>synthetic-sensitive-label</script>"}, {"status": []}):
            with self.subTest(mutation=mutation):
                document = fixture()
                document["payload"]["jobs"]["jobs"][0].update(mutation)
                with self.assertRaisesRegex(EvidenceError, r"jobs\[0\]") as error:
                    normalize_fixture(document)
                self.assertNotIn("synthetic-sensitive-label", str(error.exception))
        document = fixture()
        del document["payload"]["run"]["head_sha"]
        with self.assertRaises(EvidenceError):
            normalize_fixture(document)

    def test_canonical_schema_validates_types_enums_and_integrity(self):
        row = normalize_fixture(fixture())["records"][0]
        for mutation in ({"schema_version": 2}, {"duration_ms": False}, {"result": "GREEN"},
                         {"source_revision": None}, {"evidence_id": "a" * 64},
                         {"raw_header": "synthetic-sensitive-value"}):
            with self.subTest(mutation=mutation), self.assertRaises(EvidenceError):
                validate_record(dict(row, **mutation))
        with self.assertRaises(EvidenceError):
            validate_record({key: value for key, value in row.items() if key != "source_kind"})

    def test_noor_exact_contract_and_provenance(self):
        document = fixture("noor-browser")
        document["payload"]["classifications"] = {"example": "UNKNOWN"}
        for result, category, summary in [
            ("SKIPPED", None, "optional_check_skipped"),
            ("BLOCKED", "ENVIRONMENT_UNAVAILABLE", "browser_unavailable"),
            ("FAIL", "UNKNOWN", "unclassified_failure"),
        ]:
            record = dict(document["payload"]["records"][0], result=result,
                          failure_category=category, evidence_summary=summary)
            document["payload"]["records"].append(record)
        rows = normalize_fixture(document)["records"]
        self.assertEqual(sorted(row["result"] for row in rows), ["BLOCKED", "FAIL", "FAIL", "PASS", "SKIPPED"])
        self.assertTrue(all(row["execution_environment"] == "local:chromium" for row in rows))
        self.assertTrue(all(row["source_repository"] == "hamedonassar95/noor-ai" for row in rows))
        self.assertTrue(all(row["source_run_id"] is None and row["provenance"] == "synthetic" for row in rows))
        document["payload"]["records"][0]["failure_category"] = "UNKNOWN"
        with self.assertRaises(EvidenceError):
            normalize_fixture(document)

    def test_identity_stability_and_distinct_execution_scopes(self):
        document = fixture()
        rows = normalize_fixture(document)["records"]
        reversed_document = json.loads(json.dumps(document, sort_keys=True))
        reversed_document["payload"]["jobs"]["jobs"].reverse()
        self.assertEqual(canonical_json(rows), canonical_json(normalize_fixture(reversed_document)["records"]))
        for key, value in [("run_attempt", 2), ("head_sha", "b" * 40), ("repository", {"full_name": "example/other"})]:
            candidate = copy.deepcopy(document)
            candidate["payload"]["run"][key] = value
            other = normalize_fixture(candidate)["records"]
            self.assertTrue({r["execution_id"] for r in rows}.isdisjoint(r["execution_id"] for r in other))
        equivalent = copy.deepcopy(document)
        equivalent["payload"]["run"]["repository"]["full_name"] = "EXAMPLE/CI-DEMO"
        equivalent["payload"]["jobs"]["jobs"][0]["completed_at"] = "2026-01-01T13:00:05+01:00"
        self.assertEqual(rows, normalize_fixture(equivalent)["records"])
        browser = fixture("noor-browser")
        before = normalize_fixture(browser)["records"]
        browser["payload"]["records"][0]["browser_engine"] = "firefox"
        after = normalize_fixture(browser)["records"]
        self.assertNotEqual({r["execution_id"] for r in before}, {r["execution_id"] for r in after})

    def test_conflict_deduplication_and_required_assessment(self):
        document = fixture()
        first = normalize_fixture(document)
        rows = {row["source_job_id"]: row for row in first["records"]}
        self.assertEqual(summarize([first])["quality_assessment"], "UNKNOWN")
        self.assertEqual(summarize([first, first], policy(rows[201]))["quality_assessment"], "PASS")
        self.assertEqual(summarize([first], policy(rows[202]))["quality_assessment"], "FAIL")
        self.assertEqual(summarize([first], policy(rows[203]))["quality_assessment"], "INCOMPLETE")
        self.assertEqual(summarize([first], policy(dict(rows[201], source_revision="b" * 40)))["quality_assessment"],
                         "INCOMPLETE")
        document["payload"]["jobs"]["jobs"][0]["conclusion"] = "failure"
        second = normalize_fixture(document)
        report = summarize([second, first, first], policy(rows[201]))
        self.assertEqual(report["quality_assessment"], "INCOMPLETE")
        self.assertEqual(report["result_counts"]["PASS"], 0)
        self.assertEqual(report["result_counts"]["CONFLICT"], 1)
        self.assertEqual(report["evidence_record_count"], 4)
        self.assertEqual(len(report["conflicts"][0]["variants"]), 2)
        self.assertEqual(report, summarize([first, second], policy(rows[201])))

    def test_conflicting_source_conclusions_with_same_result_still_conflict(self):
        document = fixture()
        before = normalize_fixture(document)
        document["payload"]["jobs"]["jobs"][1]["conclusion"] = "startup_failure"
        after = normalize_fixture(document)
        report = summarize([before, after])
        self.assertEqual(report["result_counts"]["CONFLICT"], 1)
        self.assertEqual(report["result_counts"]["FAIL"], 0)

    def test_local_and_hosted_claims_cannot_satisfy_each_others_policy(self):
        browser = normalize_fixture(fixture("noor-browser"))
        required = next(row for row in browser["records"] if row["result"] == "PASS")
        hosted = fixture()
        hosted["payload"]["run"].update(
            repository={"full_name": required["source_repository"]}, head_sha=required["source_revision"],
        )
        hosted["payload"]["jobs"]["jobs"][0]["name"] = required["source_check_name"]
        hosted = normalize_fixture(hosted)
        self.assertEqual(summarize([hosted], policy(required))["quality_assessment"], "INCOMPLETE")
        both = summarize([hosted, browser], policy(required))
        self.assertEqual(both["quality_assessment"], "PASS")
        self.assertEqual(both["evidence_unit_counts"], {"workflow_job": 3, "browser_observation": 2})

    def test_pending_cancelled_blocked_unknown_and_partial_cannot_pass(self):
        document = fixture()
        required = next(row for row in normalize_fixture(document)["records"] if row["source_job_id"] == 201)
        for status, conclusion in [("queued", None), ("completed", "cancelled"),
                                   ("completed", "action_required"), ("completed", None)]:
            with self.subTest(status=status, conclusion=conclusion):
                candidate = copy.deepcopy(document)
                candidate["payload"]["jobs"]["jobs"][0].update(status=status, conclusion=conclusion)
                self.assertEqual(summarize([normalize_fixture(candidate)], policy(required))["quality_assessment"],
                                 "INCOMPLETE")
        document["payload"]["jobs"]["total_count"] = 4
        batch = normalize_fixture(document)
        self.assertEqual(batch["diagnostics"][0]["code"], "partial_github_jobs")
        self.assertEqual(summarize([batch], policy(required))["quality_assessment"], "INCOMPLETE")
        self.assertEqual(summarize([batch], policy(dict(required, provenance="user_supplied")))["quality_assessment"],
                         "INCOMPLETE")

    def test_repeated_jobs_on_one_page_are_not_extra_executions(self):
        document = fixture()
        page = document["payload"]["jobs"]
        page["jobs"].append(copy.deepcopy(page["jobs"][0]))
        report = summarize([normalize_fixture(document)])
        self.assertEqual((report["evidence_record_count"], report["execution_count"]), (3, 3))
        self.assertEqual(report["diagnostics"], [])

    def test_bounds_and_unsupported_inputs(self):
        for kind, payload in [("unknown", {}), ("github_actions", []), ("noor_browser", {"records": []}),
                              ("noor_browser", {"records": [None] * 10001})]:
            with self.subTest(kind=kind), self.assertRaises(EvidenceError):
                normalize(kind, payload, provenance="synthetic")
        with self.assertRaises(EvidenceError):
            summarize([])

    def test_offline_deterministic_report_and_raw_fields_are_omitted(self):
        document = fixture()
        document["payload"]["jobs"]["jobs"][0].update({
            "log": "synthetic-sensitive-value",
            "steps": [{"name": "never processed"}],
            "html_url": "https://example.invalid/",
        })
        with patch.object(socket, "socket", side_effect=AssertionError("network forbidden")), \
             patch.object(subprocess, "Popen", side_effect=AssertionError("process forbidden")), \
             patch("os.getenv", side_effect=AssertionError("environment access forbidden")):
            batch = normalize_fixture(document)
            result = summarize([batch, normalize_fixture(fixture("noor-browser"))])
            self.assertEqual(canonical_json(result),
                             canonical_json(summarize([normalize_fixture(fixture("noor-browser")), batch])))
            markdown = render_markdown(result)
            self.assertEqual(markdown, render_markdown(result))
        for output in (canonical_json(result), markdown):
            self.assertNotIn("synthetic-sensitive-value", output)
            self.assertNotIn("example.invalid", output)
            self.assertNotIn("never processed", output)
        self.assertIn("workflow_job", markdown)


class EvidenceCliTests(unittest.TestCase):
    def call(self, *args):
        stdout, stderr = StringIO(), StringIO()
        code = main(list(args), stdout=stdout, stderr=stderr)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_pipeline_and_advisory_fail_is_not_cli_error(self):
        source = str(FIXTURES / "github-actions.json")
        normalized = self.call("normalize", source)
        self.assertEqual(normalized[0], 0)
        self.assertEqual(self.call("normalize", source), normalized)
        with tempfile.TemporaryDirectory() as root:
            destination = Path(root) / "normalized.json"
            required = Path(root) / "policy.json"
            row = next(row for row in json.loads(normalized[1])["records"] if row["source_job_id"] == 202)
            required.write_text(json.dumps(policy(row)), encoding="utf-8")
            self.assertEqual(self.call("normalize", source, "--output", str(destination))[0], 0)
            code, output, _ = self.call("summarize", str(destination), "--policy", str(required))
            self.assertEqual((code, json.loads(output)["quality_assessment"]), (0, "FAIL"))
            self.assertIn("# CI evidence", self.call("report", str(destination))[1])
            self.assertEqual(self.call("validate", str(destination))[0], 0)
            self.assertEqual(self.call("report", source, "--output", str(destination))[0], 4)
            self.assertEqual(destination.read_text(encoding="utf-8"), normalized[1])

    def test_large_normalized_file_can_be_read_back(self):
        document = fixture()
        page = document["payload"]["jobs"]
        page["jobs"] = [dict(page["jobs"][0], id=2000 + index) for index in range(1000)]
        page["total_count"] = len(page["jobs"])
        with tempfile.TemporaryDirectory() as root:
            raw = Path(root) / "input.json"
            normalized = Path(root) / "normalized.json"
            raw.write_text(json.dumps(document), encoding="utf-8")
            self.assertEqual(self.call("normalize", str(raw), "--output", str(normalized))[0], 0)
            self.assertGreater(normalized.stat().st_size, MAX_DOCUMENT_BYTES)
            code, output, _ = self.call("summarize", str(normalized))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output)["execution_count"], 1000)

    def test_input_failures_and_safe_diagnostics(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "evidence.json"
            self.assertEqual(self.call("validate", str(path))[0], 3)
            self.assertEqual(self.call("validate", root)[0], 3)
            for content in ("", "{", '{"x":1,"x":2}', "NaN", "[" * 1200 + "]" * 1200,
                            " " * (MAX_DOCUMENT_BYTES + 1), '{"secret":"synthetic-sensitive-value"}'):
                with self.subTest(length=len(content)):
                    path.write_text(content, encoding="utf-8")
                    code, output, error = self.call("validate", str(path))
                    self.assertEqual((code, output), (2, ""))
                    self.assertNotIn("synthetic-sensitive-value", error)
                    self.assertNotIn(str(path), error)
