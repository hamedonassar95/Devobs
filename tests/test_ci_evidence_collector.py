import copy
from io import BytesIO, StringIO
import json
import re
from pathlib import Path
from socket import timeout
import tempfile
import unittest
from unittest.mock import patch

from devobs.ci_evidence.adapters import normalize
from devobs.ci_evidence.cli import main
from devobs.ci_evidence.collector import PUBLIC_ELIGIBLE, collect, render_collection_markdown
from devobs.ci_evidence.models import POLICY_FIELDS
from scripts import ci_failure_intelligence as github


FIXTURE = Path(__file__).parent / "fixtures/ci_evidence/collection.json"
REPOSITORY = "hamedonassar95/Devobs"


def request(**changes):
    return dict({
        "schema_version": 1,
        "repository": REPOSITORY,
        "workflow_run_id": 101,
        "collection_policy": {"schema_version": 1, "enabled": True, "repositories": [REPOSITORY]},
    }, **changes)


class FixtureProvider:
    def __init__(self):
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.calls = []
        self.pages = [self.data["jobs"]]
        self.final_run = None

    def get_workflow_run(self, repo, run_id, *, attempt, metadata_timeout):
        self.calls.append(("run", repo, run_id, attempt))
        return copy.deepcopy(self.final_run if self.final_run and len(self.calls) > 1 else self.data["run"])

    def get_jobs_for_run(self, repo, run_id, *, attempt, page, metadata_timeout):
        self.calls.append(("jobs", repo, run_id, attempt, page))
        answer = self.pages[page - 1]
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)


def check(row):
    return {"schema_version": 1, "required_checks": [{field: row[field] for field in POLICY_FIELDS}]}


class CollectorTests(unittest.TestCase):
    def test_denied_or_invalid_requests_make_no_calls(self):
        for change, expected in [
            ({"collection_policy": None}, "DENIED"),
            ({"collection_policy": {"schema_version": 1, "enabled": False, "repositories": [REPOSITORY]}}, "DENIED"),
            ({"collection_policy": {"schema_version": 1, "enabled": True, "repositories": ["hamedonassar95/ops"]}}, "DENIED"),
            ({"repository": "hamedonassar95/NOOR-AI", "collection_policy": {
                "schema_version": 1, "enabled": True, "repositories": ["hamedonassar95/NOOR-AI"]}}, "DENIED"),
            ({"repository": "https://example.invalid/repo"}, "INVALID"),
            ({"workflow_run_id": True}, "INVALID"),
            ({"requested_attempt": 0}, "INVALID"),
            ({"required_check_policy": {"unsupported": True}}, "INVALID"),
        ]:
            with self.subTest(change=change):
                provider = FixtureProvider()
                self.assertEqual(collect(request(**change), provider)["collection_status"], expected)
                self.assertEqual(provider.calls, [])

    def test_public_eligibility_never_exceeds_existing_public_policies(self):
        root = FIXTURE.parents[3]
        console = (root / "apps/ai-intelligence-console/publicGithubStatus.ts").read_text(encoding="utf-8")
        portfolio = (root / "assets/public-ci/portfolio-api.mjs").read_text(encoding="utf-8")
        verified = console.split("const VERIFIED_PUBLIC = new Set([", 1)[1].split("]);", 1)[0]
        targets = portfolio.split("export const PUBLIC_TARGETS", 1)[1].split("]);", 1)[0]
        names = r"'([A-Za-z0-9_-]+/[A-Za-z0-9_.-]+)'"
        self.assertEqual(PUBLIC_ELIGIBLE, {x.lower() for x in re.findall(names, verified)}
                         & {x.lower() for x in re.findall(names, targets)})
        provider = FixtureProvider()
        provider.data["run"]["repository"]["full_name"] = "hamedonassar95/ops"
        result = collect(request(repository="hamedonassar95/ops", collection_policy={
            "schema_version": 1, "enabled": True, "repositories": ["hamedonassar95/ops"],
        }), provider)
        self.assertEqual(result["collection_status"], "COMPLETE")
        self.assertTrue(all(row["source_repository"] == "hamedonassar95/ops"
                            for row in result["evidence_records"]))

    def test_malformed_run_status_prevents_job_reads(self):
        provider = FixtureProvider()
        provider.data["run"]["status"] = {"private": "synthetic-unexpected"}
        result = collect(request(), provider)
        self.assertEqual(result["diagnostics"], ["malformed_run_metadata"])
        self.assertEqual(len(provider.calls), 1)

    def test_complete_report_preserves_failure_skip_and_attempt(self):
        provider = FixtureProvider()
        result = collect(request(requested_attempt=2), provider)
        self.assertEqual(result["collection_status"], "COMPLETE")
        self.assertEqual(result["quality_assessment"], "UNKNOWN")
        self.assertEqual(result["observed_attempt"], 2)
        self.assertEqual(result["workflow_name"], "CI")
        self.assertEqual(result["completeness"], {"pages_read": 1, "expected_jobs": 3, "collected_jobs": 3})
        rows = {r["source_check_name"]: r for r in result["evidence_records"]}
        self.assertEqual({name: row["result"] for name, row in rows.items()},
                         {"Python": "PASS", "Build": "FAIL", "Browser": "SKIPPED"})
        self.assertEqual(result["provenance"]["origin"], "synthetic")
        self.assertEqual(provider.calls, [("run", "hamedonassar95/devobs", 101, 2),
                                        ("jobs", "hamedonassar95/devobs", 101, 2, 1),
                                        ("run", "hamedonassar95/devobs", 101, 2)])
        failed = collect(request(required_check_policy=check(rows["Build"])), FixtureProvider())
        self.assertEqual((failed["collection_status"], failed["quality_assessment"]), ("COMPLETE", "FAIL"))
        self.assertIn("# CI evidence", render_collection_markdown(failed))

    def test_bounded_pages_and_distinct_attempts(self):
        provider = FixtureProvider()
        rows = provider.data["jobs"]["jobs"]
        provider.pages = [{"total_count": 3, "jobs": rows[:2]}, {"total_count": 3, "jobs": rows[2:]}]
        result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "COMPLETE")
        self.assertEqual(result["completeness"]["pages_read"], 2)
        later = FixtureProvider()
        later.data["run"]["run_attempt"] = 3
        for row in later.data["jobs"]["jobs"]:
            row["run_attempt"] = 3
        next_result = collect(request(), later)
        self.assertTrue({r["execution_id"] for r in result["evidence_records"]}.isdisjoint(
            r["execution_id"] for r in next_result["evidence_records"]))

    def test_pages_stop_at_cap_and_preserve_prefix(self):
        provider = FixtureProvider()
        first = provider.data["jobs"]["jobs"][0]
        provider.pages = [{"total_count": 90, "jobs": [
            dict(first, id=start + index) for index in range(20)
        ]} for start in (1000, 1020, 1040, 1060)]
        result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "PARTIAL")
        self.assertEqual(result["diagnostics"], ["page_limit"])
        self.assertEqual(result["completeness"], {"pages_read": 4, "expected_jobs": 90, "collected_jobs": 80})
        self.assertEqual(len(provider.calls), 6)

    def test_rerun_or_incompatible_job_never_produces_pass(self):
        reference = collect(request(), FixtureProvider())
        required = check(next(r for r in reference["evidence_records"] if r["result"] == "PASS"))
        provider = FixtureProvider()
        provider.final_run = dict(provider.data["run"], run_attempt=3)
        result = collect(request(required_check_policy=required), provider)
        self.assertEqual((result["collection_status"], result["quality_assessment"]), ("PARTIAL", "INCOMPLETE"))
        self.assertIn("run_changed", result["diagnostics"])
        self.assertTrue(all(row["source_run_attempt"] == 2 for row in result["evidence_records"]))
        provider = FixtureProvider()
        rows = provider.data["jobs"]["jobs"]
        provider.pages = [{"total_count": 3, "jobs": rows[:1]},
                          {"total_count": 3, "jobs": [dict(rows[1], head_sha="b"*40)]}]
        result = collect(request(required_check_policy=required), provider)
        self.assertEqual((result["collection_status"], result["quality_assessment"]), ("PARTIAL", "INCOMPLETE"))
        self.assertEqual(result["diagnostics"], ["job_identity_mismatch"])
        self.assertEqual([r["source_job_id"] for r in result["evidence_records"]], [201])

    def test_empty_missing_and_private_metadata(self):
        for key in ("head_sha", "run_attempt"):
            provider = FixtureProvider()
            del provider.data["run"][key]
            result = collect(request(), provider)
            self.assertEqual(result["collection_status"], "PARTIAL")
            self.assertEqual(result["evidence_records"], [])
            self.assertEqual(len(provider.calls), 1)
        provider = FixtureProvider()
        provider.data["run"]["repository"]["private"] = True
        self.assertEqual(collect(request(), provider)["collection_status"], "DENIED")
        self.assertEqual(len(provider.calls), 1)
        provider = FixtureProvider()
        provider.pages = [{"total_count": 0, "jobs": []}]
        result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "PARTIAL")
        self.assertEqual(result["diagnostics"], ["empty_jobs"])
        self.assertEqual(result["evidence_records"], [])

    def test_provider_failure_status_and_prefix(self):
        for error, expected in [("rate_limited", "UNAVAILABLE"), ("timeout", "UNAVAILABLE"),
                                ("not_available", "UNAVAILABLE"), ("authorization_denied", "DENIED"),
                                ("malformed_response", "PARTIAL")]:
            with self.subTest(error=error):
                provider = FixtureProvider()
                provider.pages = [github.ActionsMetadataError(error)]
                result = collect(request(), provider)
                self.assertEqual(result["collection_status"], expected)
                self.assertIn(error, result["diagnostics"])
                self.assertEqual(result["evidence_records"], [])
        provider = FixtureProvider()
        provider.pages = [{"total_count": 3, "jobs": provider.data["jobs"]["jobs"][:1]},
                          github.ActionsMetadataError("rate_limited")]
        result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "PARTIAL")
        self.assertEqual(len(result["evidence_records"]), 1)
        self.assertEqual(len(provider.calls), 3, "rate limiting must stop requests")

    def test_sensitive_fields_not_in_results_and_canonical_roundtrip(self):
        provider = FixtureProvider()
        provider.data["run"]["authorization"] = "synthetic-unexpected"
        provider.pages[0]["jobs"][0]["steps"] = [{"log": "synthetic-unexpected"}]
        result = collect(request(), provider)
        self.assertNotIn("synthetic-unexpected", json.dumps(result))
        self.assertNotIn("synthetic-unexpected", render_collection_markdown(result))
        self.assertEqual(result, collect(request(), FixtureProvider()))
        self.assertEqual(result["evidence_records"], normalize(
            "github_actions", FixtureProvider().data, provenance="synthetic",
        )["records"])

    def test_running_attempt_cannot_claim_closed_job_coverage(self):
        provider = FixtureProvider()
        provider.data["run"]["status"] = "in_progress"
        provider.data["run"]["conclusion"] = None
        result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "PARTIAL")
        self.assertEqual(result["diagnostics"], ["run_not_complete"])
        self.assertEqual(result["completeness"]["collected_jobs"], 3)

    def test_pending_cancelled_and_unconfirmed_counts(self):
        provider = FixtureProvider()
        rows = provider.pages[0]["jobs"]
        rows[0].update(status="in_progress", conclusion=None)
        rows[1]["conclusion"] = "cancelled"
        result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "COMPLETE")
        self.assertEqual({row["result"] for row in result["evidence_records"]},
                         {"PENDING", "CANCELLED", "SKIPPED"})
        provider = FixtureProvider()
        provider.pages = [{"jobs": provider.data["jobs"]["jobs"]}]
        result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "PARTIAL")
        self.assertIsNone(result["completeness"]["expected_jobs"])

    def test_late_final_response_cannot_complete_collection(self):
        provider = FixtureProvider()
        with patch("devobs.ci_evidence.collector.monotonic", side_effect=[0, 0, 0, 0, 0, 0, 21]):
            result = collect(request(), provider)
        self.assertEqual(result["collection_status"], "PARTIAL")
        self.assertEqual(result["diagnostics"], ["timeout"])
        self.assertEqual(len(result["evidence_records"]), 3)

    def test_deadline_stops_before_next_provider_call(self):
        provider = FixtureProvider()
        with patch("devobs.ci_evidence.collector.monotonic", side_effect=[0, 0, 21]):
            result = collect(request(), provider)
        self.assertEqual(result["diagnostics"], ["timeout"])
        self.assertEqual(len(provider.calls), 1)


class FakeResponse(BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Type": "application/json", **(headers or {})}

    def getheader(self, key):
        return self.headers.get(key)


class ProviderTests(unittest.TestCase):
    def test_attempt_paths_fixed_host_get_and_no_credential_headers(self):
        client = github.GitHubActionsClient()
        with patch.object(github, "HTTPSConnection") as connect:
            transport = connect.return_value
            transport.getresponse.side_effect = [FakeResponse(b"{}"), FakeResponse(b"{}")]
            client.get_workflow_run(REPOSITORY, 101, attempt=2, metadata_timeout=5)
            client.get_jobs_for_run(REPOSITORY, 101, attempt=2, page=2, metadata_timeout=5)
        self.assertEqual([call.args[0] for call in connect.call_args_list], ["api.github.com", "api.github.com"])
        calls = transport.request.call_args_list
        self.assertEqual([call.args[:2] for call in calls], [
            ("GET", f"/repos/{REPOSITORY}/actions/runs/101/attempts/2"),
            ("GET", f"/repos/{REPOSITORY}/actions/runs/101/attempts/2/jobs?per_page=20&page=2"),
        ])
        self.assertTrue(all("Authorization" not in call.kwargs["headers"] for call in calls))

    def test_http_errors_redirect_and_response_limits(self):
        for status, headers, data, code in [
            (403, {}, b"synthetic-unexpected", "authorization_denied"),
            (403, {"X-RateLimit-Remaining":"0"}, b"", "rate_limited"),
            (403, {"Retry-After":"3"}, b"", "rate_limited"),
            (429, {}, b"", "rate_limited"),
            (404, {}, b"", "not_available"),
            (302, {"Location":"https://example.invalid/redirection"}, b"", "redirect_rejected"),
            (503, {}, b"", "provider_unavailable"),
            (200, {"Content-Type":"text/html"}, b"{}", "malformed_response"),
            (200, {"Content-Length":"90000"}, b"{}", "response_too_large"),
            (200, {}, b" " * 65537, "response_too_large"),
            (200, {}, b'{"id":1,"id":2}', "malformed_response"),
        ]:
            with self.subTest(status=status, code=code), patch.object(github, "HTTPSConnection") as connect:
                connect.return_value.getresponse.return_value = FakeResponse(data, status, headers)
                with self.assertRaisesRegex(github.ActionsMetadataError, code):
                    github.GitHubActionsClient().get_workflow_run(REPOSITORY, 101, metadata_timeout=5)
                self.assertEqual(connect.call_count, 1)

    def test_transport_timeout_and_invalid_path(self):
        with patch.object(github, "HTTPSConnection") as connect:
            connect.return_value.request.side_effect = timeout()
            with self.assertRaisesRegex(github.ActionsMetadataError, "timeout"):
                github.GitHubActionsClient().get_workflow_run(REPOSITORY, 101, metadata_timeout=5)
        with patch.object(github, "HTTPSConnection") as connect:
            with self.assertRaisesRegex(github.ActionsMetadataError, "invalid_metadata_request"):
                github.GitHubActionsClient().get_workflow_run("../other", 101, metadata_timeout=5)
            connect.assert_not_called()


class CollectionCliTests(unittest.TestCase):
    def test_cli_uses_existing_provider_and_labels_observed_imports(self):
        source = FixtureProvider().data
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.json"
            path.write_text(json.dumps(request()["collection_policy"]), encoding="utf-8")
            responses = [source["run"], source["jobs"], source["run"]]
            with patch.object(github, "HTTPSConnection") as connect:
                connect.return_value.getresponse.side_effect = [
                    FakeResponse(json.dumps(value).encode("utf-8")) for value in responses
                ]
                output, errors = StringIO(), StringIO()
                code = main(["collect", "--repository", REPOSITORY, "--run-id", "101",
                             "--collection-policy", str(path)], stdout=output, stderr=errors)
        self.assertEqual((code, errors.getvalue(), connect.call_count), (0, "", 3))
        result = json.loads(output.getvalue())
        self.assertEqual(result["provenance"], {"origin": "provider_observed", "authentication": "unverified"})
        self.assertTrue(all(row["provenance"] == "user_supplied" for row in result["evidence_records"]))

    def test_json_markdown_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.json"
            path.write_text(json.dumps(request()["collection_policy"]), encoding="utf-8")
            args = ["collect", "--repository", REPOSITORY, "--run-id", "101",
                    "--collection-policy", str(path)]
            def run(arguments, provider):
                output, errors = StringIO(), StringIO()
                code = main(arguments, stdout=output, stderr=errors, provider=provider)
                return code, output.getvalue()

            code, output = run(args, FixtureProvider())
            self.assertEqual((code, json.loads(output)["collection_status"]), (0, "COMPLETE"))
            self.assertIn("# CI evidence", run(args + ["--format", "markdown"], FixtureProvider())[1])
            self.assertEqual(run(args + ["--output", str(path)], FixtureProvider())[0], 4)
            provider = FixtureProvider()
            provider.pages = [github.ActionsMetadataError("timeout")]
            self.assertEqual(run(args, provider)[0], 6)
            provider = FixtureProvider()
            provider.pages = [{"total_count": 0, "jobs": []}]
            self.assertEqual(run(args, provider)[0], 7)
            self.assertEqual(run(args[:5], FixtureProvider())[0], 5)
            self.assertEqual(run(args[:5] + ["--collection-policy", str(path)+".missing"], FixtureProvider())[0], 3)
            self.assertEqual(run(args[:4] + ["0"] + args[5:], FixtureProvider())[0], 2)
