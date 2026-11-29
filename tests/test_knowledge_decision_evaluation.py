"""Evaluation, calibration, and partition-isolation tests for the gateway."""

from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import scripts.evaluate_knowledge_decision_gateway as gateway_evaluator
from scripts.evaluate_knowledge_decision_gateway import (
    DECISION_LABELS,
    EvaluationError,
    calculate_classification_metrics,
    decision_input_from_record,
    deterministic_stratified_folds,
    evaluate_development,
    load_development_dataset,
    parse_development_jsonl,
    serialize_report,
    verify_dataset_fingerprint,
    write_report,
)


class KnowledgeDecisionEvaluationTests(unittest.TestCase):
    def test_expected_v2_development_label_counts_are_explicit(self):
        # Full dataset-specific counts are checked in the integration test; this
        # assertion pins the public, three-way mapping contract.
        self.assertEqual(DECISION_LABELS["RETURN_CITED_ANSWER"], "ANSWER")
        self.assertEqual(DECISION_LABELS["REQUEST_CLARIFICATION"], "CLARIFY")
        self.assertEqual(DECISION_LABELS["ABSTAIN_PROJECT_SCOPE"], "ABSTAIN")
        self.assertEqual(DECISION_LABELS["ABSTAIN_NO_EVIDENCE"], "ABSTAIN")

    def test_only_development_rows_are_decoded(self):
        development = b'{"project_id":"DEVOBS","query_text":"synthetic dev","split":"development"}'
        opaque_sealed = b"opaque sealed bytes must remain undecoded"
        rows = parse_development_jsonl(
            development + b"\n" + opaque_sealed + b"\n", "queries", expected_total=2
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["query_text"], "synthetic dev")
        self.assertEqual(rows[0]["split"], "development")

    def test_dataset_fingerprint_mismatch_is_rejected(self):
        with self.assertRaises(EvaluationError) as error:
            verify_dataset_fingerprint(b"synthetic corpus", b"synthetic queries", "0" * 64)
        self.assertEqual(error.exception.code, "dataset_fingerprint_mismatch")

    def test_decision_input_excludes_expected_labels_and_ids(self):
        row = {
            "query_id": "synthetic-id",
            "query_text": "synthetic query",
            "project_id": "DEVOBS",
            "expected_answerability": "UNANSWERABLE",
            "expected_behavior": "ABSTAIN_NO_EVIDENCE",
            "expected_relevant_chunk_ids": [],
            "split": "development",
        }
        self.assertEqual(decision_input_from_record(row), {
            "query_text": "synthetic query",
            "project_id": "DEVOBS",
        })

    def test_three_class_confusion_matrix_and_metrics(self):
        truth = ["ANSWER", "ANSWER", "CLARIFY", "ABSTAIN", "ABSTAIN"]
        predicted = ["ANSWER", "ABSTAIN", "CLARIFY", "ANSWER", "ABSTAIN"]
        result = calculate_classification_metrics(truth, predicted)
        self.assertEqual(result["confusion_matrix"], {
            "labels": ["ANSWER", "CLARIFY", "ABSTAIN"],
            "rows": {
                "ANSWER": {"ANSWER": 1, "CLARIFY": 0, "ABSTAIN": 1},
                "CLARIFY": {"ANSWER": 0, "CLARIFY": 1, "ABSTAIN": 0},
                "ABSTAIN": {"ANSWER": 1, "CLARIFY": 0, "ABSTAIN": 1},
            },
        })
        self.assertEqual(result["accuracy"], 0.6)
        self.assertAlmostEqual(result["per_class"]["ANSWER"]["precision"], 0.5)
        self.assertEqual(result["per_class"]["CLARIFY"]["recall"], 1.0)

    def test_metric_input_mismatch_or_unknown_class_fails_closed(self):
        for truth, predicted in ((["ANSWER"], []), (["UNKNOWN"], ["ANSWER"])):
            with self.assertRaises(EvaluationError):
                calculate_classification_metrics(truth, predicted)

    def test_fold_assignment_is_deterministic_and_stratified(self):
        examples = [
            {"query_id": f"{label.lower()}-synthetic-{i}", "target": label}
            for label, count in (("ANSWER", 12), ("CLARIFY", 8), ("ABSTAIN", 8))
            for i in range(count)
        ]
        first = deterministic_stratified_folds(examples, folds=4)
        second = deterministic_stratified_folds(examples, folds=4)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 4)
        self.assertTrue(all(len(fold) == 7 for fold in first))
        self.assertTrue(all(len({examples[i]["target"] for i in fold}) == 3 for fold in first))

    def test_decision_label_mapping_has_only_expected_source_labels(self):
        self.assertEqual(set(DECISION_LABELS), {
            "RETURN_CITED_ANSWER", "REQUEST_CLARIFICATION",
            "ABSTAIN_NO_EVIDENCE", "ABSTAIN_PROJECT_SCOPE",
        })

    def test_only_verified_development_records_are_exposed_to_evaluation(self):
        bundle = load_development_dataset()
        self.assertEqual((len(bundle["queries"]), len(bundle["corpus"])), (80, 120))
        self.assertEqual({row["split"] for row in bundle["queries"]}, {"development"})
        self.assertEqual({row["split"] for row in bundle["corpus"]}, {"development"})
        self.assertFalse({"corpus_bytes", "query_bytes", "manifest_bytes"} & set(bundle))
        self.assertEqual(bundle["dataset_sha256"], "9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e")
        self.assertEqual(bundle["metric_contract_approval_status"], "PENDING_HUMAN_REVIEW")

    def test_full_evaluation_is_deterministic_and_report_contains_no_source_text(self):
        bundle = load_development_dataset()
        first = evaluate_development()
        second = evaluate_development()
        first_bytes = serialize_report(first)
        self.assertEqual(first_bytes, serialize_report(second))
        query_text = bundle["queries"][0]["query_text"].encode("utf-8")
        chunk_text = bundle["corpus"][0]["text"].encode("utf-8")
        self.assertNotIn(query_text, first_bytes)
        self.assertNotIn(chunk_text, first_bytes)
        self.assertEqual(first["evaluation_protocol"]["sealed_records_decoded"], 0)
        self.assertEqual(first["cross_validated_gateway"]["metrics"]["cross_project_leakage_count"], 0)

    def test_report_writer_rejects_missing_temporary_path(self):
        report = evaluate_development()
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            destination = directory / "decision-report.json"
            temporary_file = directory / "temporary-report.json"

            def open_temporary_file(**_kwargs):
                return temporary_file.open("wb")

            with (
                patch.object(gateway_evaluator, "OUTPUT_PATH", destination),
                patch.object(gateway_evaluator, "Path", return_value=None),
                patch.object(
                    gateway_evaluator.tempfile,
                    "NamedTemporaryFile",
                    side_effect=open_temporary_file,
                ),
            ):
                with self.assertRaises(EvaluationError) as error:
                    write_report(report, overwrite=True)

            self.assertEqual(error.exception.code, "report_write_failed")
            self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
