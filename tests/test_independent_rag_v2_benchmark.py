"""Regression tests for the development-only V2 RAG benchmark."""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import evaluate_independent_rag_v2 as benchmark
from scripts import validate_independent_rag_dataset as dataset


class IndependentRagV2BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = benchmark.load_dataset_bundle()
        cls.report = benchmark.evaluate_bundle(cls.bundle)

    def test_report_is_deterministic(self):
        second = benchmark.evaluate_bundle(self.bundle)
        self.assertEqual(benchmark.serialize_report(self.report), benchmark.serialize_report(second))

    def test_dataset_fingerprint_mismatch_is_rejected(self):
        invalid = copy.deepcopy(self.bundle)
        invalid["dataset_sha256"] = "0" * 64
        with self.assertRaises(benchmark.BenchmarkError) as raised:
            benchmark.evaluate_bundle(invalid)
        self.assertEqual(raised.exception.code, "dataset_fingerprint_mismatch")

    def test_parsed_record_tampering_is_rejected_against_validated_bytes(self):
        invalid = copy.deepcopy(self.bundle)
        invalid["corpus"][0]["text"] = "changed after validation"
        with self.assertRaises(benchmark.BenchmarkError) as raised:
            benchmark.evaluate_bundle(invalid)
        self.assertEqual(raised.exception.code, "development_evidence_fingerprint_mismatch")

    def test_unverified_source_commit_is_rejected(self):
        with self.assertRaises(benchmark.BenchmarkError) as raised:
            benchmark.evaluate_bundle(self.bundle, source_commit_sha="0" * 40)
        self.assertEqual(raised.exception.code, "source_commit_sha_unverified")

    def test_sealed_partition_is_not_sent_to_adapter_or_retrieval(self):
        original = benchmark.ki3._make_ki2_records
        observed = []

        def capture(chunks, project_id, split):
            observed.extend((chunk["split"], project_id, split) for chunk in chunks)
            return original(chunks, project_id, split)

        with mock.patch.object(benchmark.ki3, "_make_ki2_records", side_effect=capture):
            benchmark.evaluate_bundle(self.bundle)
        self.assertEqual(len(observed), 120)
        self.assertTrue(all(split == "development" and arg_split == "development"
                            for split, _project, arg_split in observed))
        self.assertFalse(self.report["evaluation_scope"]["sealed_records_used_for_retrieval"])
        self.assertNotIn("sealed_evaluation", self.report["breakdowns"])

    def test_project_indexes_and_results_are_isolated(self):
        self.assertEqual(self.report["isolation"]["cross_project_leakage_count"], 0)
        corpus = {row["chunk_id"]: row for row in self.bundle["corpus"]
                  if row["split"] == "development"}
        for result in self.report["per_query_results"]:
            self.assertTrue(all(corpus[chunk_id]["project_id"] == result["project_id"]
                                for chunk_id in result["retrieved_chunk_ids"]))

    def test_invalid_metric_evidence_is_rejected(self):
        queries = [copy.deepcopy(self.bundle["queries"][0])]
        corpus = [copy.deepcopy(row) for row in self.bundle["corpus"]
                  if row["split"] == "development"]
        rows = [{"query_id": queries[0]["query_id"], "project_id": queries[0]["project_id"],
                 "split": "development", "status": "COMPLETED", "retrieved_chunk_ids": ["absent"]}]
        with self.assertRaises(benchmark.BenchmarkError):
            benchmark.calculate_group_metrics(queries, corpus, rows)

    def test_empty_retrieval_is_recorded_without_fabricating_a_hit(self):
        summary = self.report["aggregate"]
        self.assertGreaterEqual(summary["empty_result_query_count"], 0)
        self.assertLessEqual(summary["empty_result_query_count"], summary["query_count"])
        self.assertEqual(summary["metrics"]["retrieval_coverage"]["value"],
                         (summary["query_count"] - summary["empty_result_query_count"])
                         / summary["query_count"])

    def test_empty_results_score_zero_for_an_answerable_query(self):
        query = next(row for row in self.bundle["queries"]
                     if row["split"] == "development"
                     and row["expected_answerability"] == "ANSWERABLE")
        corpus = [row for row in self.bundle["corpus"] if row["split"] == "development"]
        row = {"query_id": query["query_id"], "project_id": query["project_id"],
               "split": "development", "status": "COMPLETED", "retrieved_chunk_ids": []}
        metrics = benchmark.calculate_group_metrics([query], corpus, [row])
        self.assertEqual(metrics["metrics"]["precision_at_5"]["value"], 0.0)
        self.assertEqual(metrics["metrics"]["recall_at_5"]["value"], 0.0)
        self.assertEqual(metrics["metrics"]["retrieval_coverage"]["value"], 0.0)

    def test_empty_unanswerable_result_is_a_correct_abstention(self):
        query = next(row for row in self.bundle["queries"]
                     if row["split"] == "development"
                     and row["expected_behavior"] == "ABSTAIN_NO_EVIDENCE")
        corpus = [row for row in self.bundle["corpus"] if row["split"] == "development"]
        row = {"query_id": query["query_id"], "project_id": query["project_id"],
               "split": "development", "status": "COMPLETED", "retrieved_chunk_ids": []}
        metrics = benchmark.calculate_group_metrics([query], corpus, [row])
        self.assertIsNone(metrics["metrics"]["normalized_precision_at_5"]["value"])
        self.assertEqual(metrics["unanswerable_behavior"]["abstention_rate"], 1.0)

    def test_unanswerable_queries_are_reported_explicitly(self):
        rows = self.report["breakdowns"]["by_answerability"]["UNANSWERABLE"]
        self.assertGreater(rows["query_count"], 0)
        self.assertIn("unanswerable_behavior", rows)
        self.assertEqual(rows["metrics"]["recall_at_5"]["status"], "NOT_APPLICABLE")
        behavior = rows["unanswerable_behavior"]
        self.assertEqual(behavior["abstention_required_query_count"], 20)
        self.assertEqual(behavior["false_positive_query_rate"], 1.0)
        self.assertEqual(behavior["clarification_required_query_count"], 8)
        finding = self.report["diagnostic_findings"][0]
        self.assertEqual(len(finding["affected_query_ids"]), 20)
        self.assertEqual(len(finding["clarification_queries_with_candidates"]), 8)

    def test_loaded_bundle_and_report_contain_development_partition_only(self):
        self.assertEqual({row["split"] for row in self.bundle["queries"]}, {"development"})
        self.assertEqual({row["split"] for row in self.bundle["corpus"]}, {"development"})
        report_ids = {row["query_id"] for row in self.report["per_query_results"]}
        report_ids.update(item for row in self.report["per_query_results"]
                          for item in row["retrieved_chunk_ids"])
        self.assertNotIn("sealed_evaluation", benchmark.serialize_report(self.report).decode("utf-8"))
        self.assertTrue(report_ids)

    def test_mixed_partition_bundle_fails_closed(self):
        invalid = copy.deepcopy(self.bundle)
        invalid["queries"][0]["split"] = "sealed_evaluation"
        invalid["development_evidence_sha256"] = benchmark.development_evidence_fingerprint(
            invalid["corpus"], invalid["queries"],
        )
        with self.assertRaises(benchmark.BenchmarkError) as raised:
            benchmark.evaluate_bundle(invalid)
        self.assertEqual(raised.exception.code, "mixed_partition_input_denied")

    def test_v1_fingerprints_are_preserved(self):
        self.assertEqual(dataset.verify_historical_fingerprints(), {
            "dataset_sha256": benchmark.EXPECTED_V1_DATASET_SHA256,
            "historical_report_sha256": benchmark.EXPECTED_V1_REPORT_SHA256,
        })

    def test_metric_contract_is_reused_and_remains_pending(self):
        contract = self.report["metric_contract"]
        self.assertEqual(contract["version"], "devobs-rag-metrics-v2.0.0")
        self.assertEqual(contract["approval_status"], "PENDING_HUMAN_REVIEW")
        self.assertFalse(contract["active"])
        self.assertEqual(self.report["acceptance_assessment"]["status"],
                         "DIAGNOSTIC_ONLY_NOT_APPROVED")

    def test_normalized_precision_preserves_hit_and_oracle_counts(self):
        metric = self.report["aggregate"]["metrics"]["normalized_precision_at_5"]
        self.assertEqual(metric["value"], 1.0)
        self.assertEqual(metric["normalized_relevant_hit_count"], 52)
        self.assertEqual(metric["oracle_relevant_slot_count"], 52)

    def test_required_breakdowns_are_present(self):
        self.assertEqual(set(self.report["breakdowns"]), {
            "by_language", "by_project", "by_category", "by_difficulty", "by_answerability",
        })

    def test_generation_metrics_are_explicitly_unmeasured(self):
        self.assertEqual({key: self.report["unavailable_metrics"][key] for key in (
            "faithfulness", "answer_relevance", "answer_citation_accuracy",
        )}, {
            "faithfulness": "NOT_MEASURED_NO_GENERATION_PIPELINE",
            "answer_relevance": "NOT_MEASURED_NO_GENERATION_PIPELINE",
            "answer_citation_accuracy": "NOT_MEASURED_NO_GENERATED_ANSWERS",
        })

    def test_report_excludes_source_text_and_volatile_timing(self):
        encoded = benchmark.serialize_report(self.report).decode("utf-8")
        for chunk in self.bundle["corpus"]:
            self.assertNotIn(chunk["text"], encoded)
        for query in self.bundle["queries"]:
            self.assertNotIn(query["query_text"], encoded)
        self.assertNotIn("elapsed_seconds", encoded)
        self.assertNotIn("generated_at", encoded)

    def test_report_fingerprint_is_stable(self):
        payload = dict(self.report)
        expected = payload.pop("report_sha256")
        self.assertEqual(hashlib.sha256(benchmark._canonical_json(payload)).hexdigest(), expected)

    def test_default_report_write_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset_dir = Path(directory) / "v2"
            destination = dataset_dir / "reports" / "development-baseline.json"
            destination.parent.mkdir(parents=True)
            destination.write_text("existing", encoding="utf-8")
            with mock.patch.object(benchmark, "DATASET_DIR", dataset_dir), \
                    mock.patch.object(benchmark, "REPORT_PATH", destination):
                with self.assertRaises(benchmark.BenchmarkError) as raised:
                    benchmark.write_report(self.report)
            self.assertEqual(raised.exception.code, "report_exists")
            self.assertEqual(destination.read_text(encoding="utf-8"), "existing")


if __name__ == "__main__":
    unittest.main()
