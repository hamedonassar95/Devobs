import copy
import json
import unittest
from pathlib import Path

from devobs.ci_evidence.adapters import normalize
from devobs.ci_evidence.collector import collect
from devobs.ci_evidence.history.analysis import compare
from devobs.ci_evidence.history.models import make_snapshot
from devobs.ci_evidence.models import EvidenceError
from test_ci_evidence_collector import FixtureProvider, check, request
from test_ci_evidence_history_storage import batch


class IngestionTests(unittest.TestCase):
    def test_preserves_import_source_origin_and_noor_missing_times(self):
        imported = make_snapshot(batch(provenance="user_supplied"))
        self.assertEqual(imported["provenance"], {"origin": "imported", "authentication": "unverified"})
        self.assertEqual(imported["evidence_records"][0]["provenance"], "user_supplied")
        fixture = Path(__file__).parent / "fixtures/ci_evidence/noor-browser.json"
        document = json.loads(fixture.read_text(encoding="utf-8"))
        document["payload"]["records"] = document["payload"]["records"][:1]
        browser = make_snapshot(normalize("noor_browser", document["payload"], provenance="synthetic"))
        self.assertIsNone(browser["observed_at"])
        self.assertIsNone(browser["source_run_attempt"])
        self.assertEqual(browser["execution_environment"], "local:chromium")

    def test_collector_origin_remains_an_unverified_claim(self):
        # The fixture returns metadata shaped like a provider result. No provider is contacted.
        observed_claim = collect(request(), FixtureProvider(), origin="provider_observed")
        synthetic = collect(request(), FixtureProvider())
        self.assertEqual(observed_claim["collection_status"], "COMPLETE")
        first, second = make_snapshot(observed_claim), make_snapshot(synthetic)
        self.assertEqual(first["provenance"], {"origin": "provider_observed", "authentication": "unverified"})
        self.assertEqual(first["evidence_records"][0]["provenance"], "user_supplied")
        self.assertNotEqual(first["snapshot_id"], second["snapshot_id"])
        self.assertNotIn("report", first)
        self.assertEqual(first["workflow_name"], "CI")

    def test_preserves_required_policy_and_rejects_forged_assessment(self):
        result = collect(request(), FixtureProvider())
        row = next(row for row in result["evidence_records"] if row["result"] == "FAIL")
        policy = check(row)
        result = collect(request(required_check_policy=policy), FixtureProvider())
        snapshot = make_snapshot(result)
        self.assertEqual(snapshot["required_check_policy"], policy)
        self.assertEqual(snapshot["quality_assessment"]["quality_assessment"], "FAIL")
        malformed = copy.deepcopy(result)
        malformed["report"]["quality_assessment"] = "PASS"
        with self.assertRaisesRegex(EvidenceError, "collection_report_mismatch"):
            make_snapshot(malformed)

    def test_wrong_provenance_does_not_satisfy_recorded_required_check(self):
        snapshots = []
        for number, revision in ((101, "a" * 40), (102, "b" * 40)):
            provider = FixtureProvider()
            provider.data["run"].update(id=number, head_sha=revision)
            for row in provider.pages[0]["jobs"]:
                row.update(run_id=number, head_sha=revision, conclusion="success")
            rows = collect(request(workflow_run_id=number), provider)["evidence_records"]
            row = next(item for item in rows if item["source_check_name"] == "Python")
            selector = check(dict(row, provenance="user_supplied"))
            copied = collect(request(workflow_run_id=number, required_check_policy=selector), provider)
            self.assertEqual(copied["report"]["required_checks"][0]["status"], "MISSING")
            snapshots.append(make_snapshot(copied))
        result = compare(*snapshots)
        self.assertEqual(result["comparison_status"], "INCOMPLETE")
        self.assertEqual(result["transition_counts"]["MISSING"], 1)

    def test_denial_and_partial_collection_are_not_success(self):
        provider = FixtureProvider()
        denied = make_snapshot(collect(request(collection_policy=None), provider))
        self.assertEqual(denied["collection_status"], "DENIED")
        self.assertIsNone(denied["source_revision"])
        self.assertEqual(denied["evidence_records"], [])
        self.assertEqual(provider.calls, [])
        provider.pages = [{"total_count": 3, "jobs": provider.data["jobs"]["jobs"][:1]}] * 2
        partial = make_snapshot(collect(request(), provider))
        self.assertEqual(partial["collection_status"], "PARTIAL")
        self.assertEqual(partial["diagnostics"][0]["code"], "partial_github_jobs")
        self.assertNotEqual(partial["quality_assessment"]["quality_assessment"], "PASS")

    def test_rejects_mixed_source_scope_and_private_payload_fields(self):
        mixed = batch()
        mixed["records"].extend(batch(repository="owner/unrelated")["records"])
        with self.assertRaisesRegex(EvidenceError, "mixed_snapshot_scope"):
            make_snapshot(mixed)
        raw = batch()
        raw["records"][0]["raw_log"] = "fixture content must not be imported"
        with self.assertRaisesRegex(EvidenceError, "invalid_record_fields"):
            make_snapshot(raw)
