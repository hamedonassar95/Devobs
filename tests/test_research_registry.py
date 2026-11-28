"""Offline contract tests for the metadata-only research registry."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.validate_research_registry import (
    DEFAULT_MANIFEST_PATH,
    format_validation_report,
    validate_registry_bytes,
)


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate_research_registry.py"


def valid_bytes() -> bytes:
    return DEFAULT_MANIFEST_PATH.read_bytes()


def validate_mutation(mutate) -> dict[str, object]:
    registry = json.loads(valid_bytes())
    mutate(registry)
    raw = json.dumps(registry, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return validate_registry_bytes(raw)


class ResearchRegistryTests(unittest.TestCase):
    def test_checked_in_registry_is_valid_and_covers_all_topics(self) -> None:
        report = validate_registry_bytes(valid_bytes())
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["source_count"], 9)
        self.assertEqual(report["topic_count"], 8)

    def test_duplicate_source_ids_are_rejected(self) -> None:
        report = validate_mutation(
            lambda value: value["sources"].append(copy.deepcopy(value["sources"][0]))
        )
        self.assertIn("duplicate_source_id", report["error_codes"])

    def test_missing_required_source_field_is_rejected(self) -> None:
        report = validate_mutation(
            lambda value: value["sources"][0].pop("source_id")
        )
        self.assertIn("source_record_invalid", report["error_codes"])

    def test_missing_required_registry_field_is_rejected(self) -> None:
        report = validate_mutation(lambda value: value.pop("registry_id"))
        self.assertIn("root_fields_invalid", report["error_codes"])

    def test_unknown_license_is_explicit_and_ingestion_stays_denied(self) -> None:
        report = validate_registry_bytes(valid_bytes())
        registry = json.loads(valid_bytes())
        self.assertTrue(all(item["license_status"] == "UNKNOWN" for item in registry["sources"]))
        self.assertTrue(all(item["external_ingestion_permission"] == "DENIED" for item in registry["sources"]))
        self.assertTrue(report["ok"], report)

    def test_unknown_license_cannot_be_used_to_allow_ingestion(self) -> None:
        report = validate_mutation(
            lambda value: value["sources"][0].__setitem__("external_ingestion_permission", "ALLOWED")
        )
        self.assertIn("external_ingestion_not_denied", report["error_codes"])

    def test_global_default_cannot_enable_external_ingestion(self) -> None:
        report = validate_mutation(
            lambda value: value["defaults"].__setitem__("external_ingestion_permission", "ALLOWED")
        )
        self.assertIn("defaults_invalid", report["error_codes"])

    def test_human_approval_cannot_be_disabled(self) -> None:
        report = validate_mutation(
            lambda value: value["sources"][0].__setitem__("human_approval_required", False)
        )
        self.assertIn("human_approval_required", report["error_codes"])

    def test_unrecognized_license_state_is_rejected(self) -> None:
        report = validate_mutation(
            lambda value: value["sources"][0].__setitem__("license_status", "OPEN")
        )
        self.assertIn("source_record_invalid", report["error_codes"])

    def test_project_isolation_requires_one_allowlisted_project(self) -> None:
        report = validate_mutation(
            lambda value: value["sources"][0].__setitem__("target_project", ["DEVOBS", "CINEFORGE_AI"])
        )
        self.assertIn("source_record_invalid", report["error_codes"])

    def test_unknown_project_is_rejected(self) -> None:
        report = validate_mutation(
            lambda value: value["sources"][0].__setitem__("target_project", "BOTH")
        )
        self.assertIn("source_record_invalid", report["error_codes"])

    def test_every_record_is_scoped_to_exactly_one_project(self) -> None:
        registry = json.loads(valid_bytes())
        projects = {item["target_project"] for item in registry["sources"]}
        self.assertEqual(projects, {"DEVOBS", "CINEFORGE_AI"})
        self.assertTrue(all(type(item["target_project"]) is str for item in registry["sources"]))

    def test_repeated_validation_report_is_deterministic_and_sanitized(self) -> None:
        registry = json.loads(valid_bytes())
        registry["sources"][0]["title"] = "SYNTHETIC_PRIVATE_MARKER"
        registry["sources"][0]["external_ingestion_permission"] = "ALLOWED"
        raw = json.dumps(registry, ensure_ascii=False).encode("utf-8")
        first = format_validation_report(validate_registry_bytes(raw))
        second = format_validation_report(validate_registry_bytes(raw))
        self.assertEqual(first, second)
        self.assertNotIn("SYNTHETIC_PRIVATE_MARKER", first)
        self.assertIn('"external_ingestion_not_denied"', first)

    def test_duplicate_json_keys_are_rejected_without_echoing_input(self) -> None:
        report = validate_registry_bytes(b'{"schema_version":1,"schema_version":1}')
        self.assertIn("duplicate_json_key", report["error_codes"])
        self.assertNotIn("schema_version", format_validation_report(report))

    def test_malformed_json_is_rejected(self) -> None:
        report = validate_registry_bytes(b"{malformed")
        self.assertIn("malformed_json", report["error_codes"])

    def test_oversized_input_is_rejected_before_json_parsing(self) -> None:
        report = validate_registry_bytes(b" " * (256 * 1024 + 1))
        self.assertIn("input_too_large", report["error_codes"])

    def test_validation_does_not_open_network_connections(self) -> None:
        with patch.object(socket, "create_connection", side_effect=AssertionError("network attempted")):
            report = validate_registry_bytes(valid_bytes())
        self.assertTrue(report["ok"], report)

    def test_cli_returns_zero_for_valid_registry_and_one_for_invalid_registry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "registry.json"
            input_path.write_bytes(valid_bytes())
            good = subprocess.run(
                [sys.executable, str(SCRIPT), "--input", str(input_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
            input_path.write_text('{"schema_version":1}', encoding="utf-8")
            bad = subprocess.run(
                [sys.executable, str(SCRIPT), "--input", str(input_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        self.assertEqual(bad.returncode, 1)
        self.assertNotIn("/registry.json", bad.stdout + bad.stderr)


if __name__ == "__main__":
    unittest.main()
