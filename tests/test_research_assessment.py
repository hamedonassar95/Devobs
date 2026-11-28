"""Offline tests for the rights and relevance assessment contract."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.validate_research_assessment import (
    DEFAULT_ASSESSMENT_PATH,
    DEFAULT_REGISTRY_PATH,
    assessment_schema_is_valid,
    format_validation_report,
    validate_assessment_bytes,
    validate_assessment_data,
)


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate_research_assessment.py"


def assessment_data() -> dict[str, object]:
    return json.loads(DEFAULT_ASSESSMENT_PATH.read_text(encoding="utf-8"))


def registry_data() -> dict[str, object]:
    return json.loads(DEFAULT_REGISTRY_PATH.read_text(encoding="utf-8"))


def validate_change(change, *, registry_change=None) -> dict[str, object]:
    assessment = assessment_data()
    registry = registry_data()
    change(assessment)
    if registry_change is not None:
        registry_change(registry)
    return validate_assessment_data(assessment, registry)


class ResearchAssessmentTests(unittest.TestCase):
    def test_checked_in_assessment_resolves_registry_source(self) -> None:
        report = validate_assessment_bytes(DEFAULT_ASSESSMENT_PATH.read_bytes())
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["source_id"], "rr-ragas-evaluation-paper")
        self.assertEqual(report["assessment_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(report["ingestion_permission"], "DENIED")

    def test_unknown_source_reference_is_rejected(self) -> None:
        report = validate_change(
            lambda value: value["source_reference"].__setitem__("source_id", "rr-unknown-source")
        )
        self.assertIn("source_reference_invalid", report["error_codes"])

    def test_reference_must_match_registry_title_and_url(self) -> None:
        report = validate_change(
            lambda value: value["source_reference"].__setitem__("title", "unrelated title")
        )
        self.assertIn("source_reference_invalid", report["error_codes"])

    def test_missing_license_evidence_fails_closed(self) -> None:
        report = validate_change(
            lambda value: value["rights_assessment"].pop("license_evidence")
        )
        self.assertIn("license_evidence_missing", report["error_codes"])

    def test_unknown_license_evidence_is_not_accepted_as_verified(self) -> None:
        report = validate_change(
            lambda value: value["rights_assessment"]["license_evidence"].__setitem__(
                "status", "UNKNOWN"
            )
        )
        self.assertIn("license_evidence_invalid", report["error_codes"])

    def test_ingestion_permission_cannot_be_enabled(self) -> None:
        report = validate_change(
            lambda value: value["controls"].__setitem__("external_ingestion_permission", "ALLOWED")
        )
        self.assertIn("ingestion_not_denied", report["error_codes"])

    def test_human_approval_cannot_be_claimed_or_bypassed(self) -> None:
        report = validate_change(
            lambda value: value["human_approval"].__setitem__("status", "APPROVED")
        )
        self.assertIn("human_approval_not_pending", report["error_codes"])

    def test_missing_human_approval_requirement_is_rejected(self) -> None:
        report = validate_change(
            lambda value: value["human_approval"].__setitem__("required", False)
        )
        self.assertIn("human_approval_not_pending", report["error_codes"])

    def test_invalid_registry_fails_closed(self) -> None:
        report = validate_change(
            lambda _value: None,
            registry_change=lambda value: value["defaults"].__setitem__(
                "external_ingestion_permission", "ALLOWED"
            ),
        )
        self.assertIn("source_registry_invalid", report["error_codes"])

    def test_schema_is_closed_and_matches_runtime_contract(self) -> None:
        self.assertTrue(assessment_schema_is_valid())

    def test_validation_report_is_deterministic_and_does_not_echo_values(self) -> None:
        report = validate_change(
            lambda value: value["source_reference"].__setitem__(
                "title", "PRIVATE_SYNTHETIC_MARKER"
            )
        )
        rendered = format_validation_report(report)
        self.assertEqual(rendered, format_validation_report(report))
        self.assertNotIn("PRIVATE_SYNTHETIC_MARKER", rendered)
        self.assertIn('"ok":false', rendered)

    def test_duplicate_json_keys_are_rejected_without_echo(self) -> None:
        report = validate_assessment_bytes(b'{"schema_version":1,"schema_version":1}')
        self.assertIn("duplicate_json_key", report["error_codes"])
        self.assertNotIn("schema_version", format_validation_report(report))

    def test_malformed_and_oversized_json_are_rejected(self) -> None:
        malformed = validate_assessment_bytes(b"{invalid")
        oversized = validate_assessment_bytes(b" " * (64 * 1024 + 1))
        self.assertIn("malformed_json", malformed["error_codes"])
        self.assertIn("input_too_large", oversized["error_codes"])

    def test_metric_set_is_complete_and_proposed_only(self) -> None:
        report = validate_assessment_bytes(DEFAULT_ASSESSMENT_PATH.read_bytes())
        self.assertTrue(report["ok"], report)
        assessment = assessment_data()
        metric_ids = {item["metric_id"] for item in assessment["proposed_evaluation_metrics"]}
        self.assertEqual(metric_ids, {
            "recall_at_k", "precision_at_k", "mrr", "faithfulness",
            "answer_relevance", "citation_accuracy",
        })
        self.assertTrue(all(
            item["implementation_status"] == "PROPOSED_NOT_IMPLEMENTED"
            for item in assessment["proposed_evaluation_metrics"]
        ))

    def test_project_relevance_does_not_extend_registry_scope(self) -> None:
        report = validate_change(
            lambda value: value["project_relevance"]["CINEFORGE_AI"].__setitem__(
                "status", "DIRECT_RESEARCH_RELEVANCE"
            )
        )
        self.assertIn("project_scope_invalid", report["error_codes"])

    def test_local_validation_does_not_open_network_connections(self) -> None:
        with patch.object(socket, "create_connection", side_effect=AssertionError("network attempted")):
            report = validate_assessment_bytes(DEFAULT_ASSESSMENT_PATH.read_bytes())
        self.assertTrue(report["ok"], report)

    def test_cli_exit_codes_and_output_are_sanitized(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "assessment.json"
            source.write_bytes(DEFAULT_ASSESSMENT_PATH.read_bytes())
            good = subprocess.run(
                [sys.executable, str(SCRIPT), "--input", str(source)],
                check=False, capture_output=True, text=True, timeout=10,
            )
            data = assessment_data()
            data["source_reference"]["title"] = "PRIVATE_SYNTHETIC_MARKER"
            source.write_text(json.dumps(data), encoding="utf-8")
            bad = subprocess.run(
                [sys.executable, str(SCRIPT), "--input", str(source)],
                check=False, capture_output=True, text=True, timeout=10,
            )
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertNotEqual(bad.returncode, 0)
        self.assertNotIn("PRIVATE_SYNTHETIC_MARKER", bad.stdout + bad.stderr)
        self.assertNotIn(temporary, bad.stdout + bad.stderr)


if __name__ == "__main__":
    unittest.main()
