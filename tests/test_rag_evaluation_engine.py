"""Deterministic offline evaluation tests for the KI-3 BM25 retriever."""

from __future__ import annotations

import io
import json
import math
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.evaluate_synthetic_rag import (
    RAGEvaluationError,
    evaluate_dataset_bytes,
    main,
    render_report,
    score_retrieval,
    _source_id_for_chunk,
)
from scripts.validate_synthetic_evaluation import DatasetValidationError, validate_dataset_bytes
from tests.fixtures.knowledge.legacy_rag_synthetic import build_synthetic_v1_dataset


ROOT = Path(__file__).resolve().parents[1]


def dataset_bytes() -> tuple[bytes, bytes, bytes]:
    return build_synthetic_v1_dataset()


class RAGEvaluationMetricsTests(unittest.TestCase):
    def test_hand_calculated_binary_relevance_metrics(self):
        result = score_retrieval(["a", "irrelevant", "b"], {"a", "b"})
        metrics = result["metrics"]
        self.assertEqual(metrics["precision_at_1"], 1.0)
        self.assertEqual(metrics["recall_at_1"], 0.5)
        self.assertEqual(metrics["hit_rate_at_1"], 1.0)
        self.assertAlmostEqual(metrics["precision_at_3"], 2 / 3)
        self.assertEqual(metrics["recall_at_3"], 1.0)
        self.assertEqual(metrics["hit_rate_at_3"], 1.0)
        self.assertEqual(metrics["mrr"], 1.0)
        expected_ndcg = (1.0 + 1.0 / math.log2(4)) / (1.0 + 1.0 / math.log2(3))
        self.assertAlmostEqual(metrics["ndcg_at_5"], expected_ndcg)

    def test_answerable_empty_retrieval_is_scored_as_zero(self):
        metrics = score_retrieval([], {"gold"})["metrics"]
        for name in ("precision_at_1", "recall_at_1", "hit_rate_at_1", "mrr", "ndcg_at_5"):
            self.assertEqual(metrics[name], 0.0)

    def test_unanswerable_metrics_are_undefined_except_precision(self):
        metrics = score_retrieval(["decoy"], set())["metrics"]
        self.assertEqual(metrics["precision_at_1"], 0.0)
        for name in ("recall_at_1", "hit_rate_at_1", "mrr", "ndcg_at_5"):
            self.assertIsNone(metrics[name])

    def test_duplicate_results_are_deduplicated_and_counted(self):
        result = score_retrieval(["a", "a", "b"], {"a", "b"})
        self.assertEqual(result["unique_ids"], ["a", "b"])
        self.assertEqual(result["duplicate_result_count"], 1)
        self.assertAlmostEqual(result["metrics"]["precision_at_3"], 2 / 3)


class RAGEvaluationEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus_bytes, cls.query_bytes, cls.manifest_bytes = dataset_bytes()
        cls.synthetic_dataset_sha256 = json.loads(cls.manifest_bytes)["dataset_sha256"]

    def evaluate(self, runner=None):
        with mock.patch("scripts.evaluate_synthetic_rag.APPROVED_DATASET_SHA256", self.synthetic_dataset_sha256):
            return evaluate_dataset_bytes(
                self.corpus_bytes,
                self.query_bytes,
                self.manifest_bytes,
                retrieval_runner=runner,
            )

    def test_approved_dataset_and_counts_are_reported(self):
        report = self.evaluate()
        self.assertEqual(report["dataset"]["dataset_sha256"], self.synthetic_dataset_sha256)
        self.assertEqual(report["counts"]["evaluated_query_count"], 128)
        self.assertEqual(report["counts"]["evaluated_corpus_chunk_count"], 192)
        self.assertEqual(report["counts"]["query_count_by_split"], {"development": 36, "evaluation": 92})
        evaluation = report["breakdowns"]["evaluation_split"]
        self.assertEqual(evaluation["by_language"]["ar"]["query_count"] + evaluation["by_language"]["en"]["query_count"], 92)
        self.assertEqual(evaluation["by_project"]["CINEFORGE_AI"]["classification"], "SYNTHETIC_ONLY_NOT_RUNTIME_VERIFIED")

    def test_checksum_tampering_is_rejected(self):
        manifest = json.loads(self.manifest_bytes)
        manifest["dataset_sha256"] = "0" * 64
        with self.assertRaises(RAGEvaluationError):
            evaluate_dataset_bytes(
                self.corpus_bytes, self.query_bytes,
                json.dumps(manifest, sort_keys=True).encode(),
            )

    def test_missing_evidence_is_rejected(self):
        for args in (
            (None, self.query_bytes, self.manifest_bytes),
            (self.corpus_bytes, None, self.manifest_bytes),
            (self.corpus_bytes, self.query_bytes, None),
        ):
            with self.subTest(missing=args.index(None)), self.assertRaises(RAGEvaluationError):
                evaluate_dataset_bytes(*args)

    def test_malformed_and_duplicate_key_json_is_rejected(self):
        with self.assertRaises(RAGEvaluationError):
            evaluate_dataset_bytes(b"{", self.query_bytes, self.manifest_bytes)
        duplicate_manifest = self.manifest_bytes.replace(b'"schema_version": 1', b'"schema_version":1,"schema_version":1')
        with self.assertRaises(RAGEvaluationError):
            evaluate_dataset_bytes(self.corpus_bytes, self.query_bytes, duplicate_manifest)

    def test_missing_relevance_labels_are_rejected(self):
        rows = [json.loads(line) for line in self.query_bytes.splitlines()]
        del rows[0]["expected_relevant_chunk_ids"]
        mutated = b"\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode() for row in rows) + b"\n"
        manifest = json.loads(self.manifest_bytes)
        manifest["files"][1]["sha256"] = __import__("hashlib").sha256(mutated).hexdigest()
        digest = __import__("hashlib").sha256()
        digest.update(b"synthetic_corpus.jsonl\0" + self.corpus_bytes + b"\0")
        digest.update(b"synthetic_queries.jsonl\0" + mutated + b"\0")
        manifest["dataset_sha256"] = digest.hexdigest()
        updated_manifest = json.dumps(manifest).encode()
        with self.assertRaises(DatasetValidationError):
            validate_dataset_bytes(self.corpus_bytes, mutated, updated_manifest)
        with self.assertRaises(RAGEvaluationError):
            evaluate_dataset_bytes(self.corpus_bytes, mutated, updated_manifest)

    def test_report_is_byte_deterministic_and_content_free(self):
        first = render_report(self.evaluate())
        second = render_report(self.evaluate())
        self.assertEqual(first, second)
        self.assertIn(self.synthetic_dataset_sha256, first)
        self.assertNotIn("SYNTHETIC NOTE:", first)
        self.assertNotIn("SYNTHETIC SCENARIO", first)

    def test_split_and_project_partitions_are_separate(self):
        report = self.evaluate()
        partitions = report["index_partitions"]
        self.assertEqual(len(partitions), 4)
        self.assertEqual({item["corpus_chunk_count"] for item in partitions if item["project_id"] == "DEVOBS"}, {50, 94})
        self.assertEqual({item["corpus_chunk_count"] for item in partitions if item["project_id"] == "CINEFORGE_AI"}, {18, 30})
        self.assertEqual(report["isolation"]["cross_split_violation_count"], 0)

    def test_declared_cross_project_cases_are_denied(self):
        report = self.evaluate()
        isolation = report["isolation"]
        self.assertEqual(isolation["denied_cross_project_access_case_count"], 16)
        self.assertEqual(isolation["cross_project_violation_count"], 0)
        self.assertEqual(isolation["out_of_scope_candidate_denial_rate"], 1.0)

    def test_injected_cross_project_result_blocks_acceptance(self):
        def leaking_runner(index, query, top_k):
            if query["expected_behavior"] == "ABSTAIN_PROJECT_SCOPE":
                foreign_id = query["out_of_scope_candidate_chunk_ids"][0]
                return [{"source_id": _source_id_for_chunk(foreign_id), "chunk_id": "engine-result"}]
            return index.search(query["query_text"], top_k=top_k)

        report = self.evaluate(leaking_runner)
        self.assertGreater(report["isolation"]["cross_project_violation_count"], 0)
        self.assertEqual(report["acceptance_status"], "BLOCKED")
        self.assertTrue(report["failed_queries"])

    def test_injected_cross_split_result_blocks_acceptance(self):
        chunks = [json.loads(line) for line in self.corpus_bytes.splitlines()]

        def leaking_runner(_index, query, _top_k):
            foreign = next(
                chunk for chunk in chunks
                if chunk["project_id"] == query["project_id"] and chunk["split"] != query["split"]
            )
            return [{"source_id": _source_id_for_chunk(foreign["chunk_id"]), "chunk_id": "synthetic-engine-result"}]

        report = self.evaluate(leaking_runner)
        self.assertGreater(report["isolation"]["cross_split_violation_count"], 0)
        self.assertEqual(report["acceptance_status"], "BLOCKED")

    def test_unrecognized_retrieval_reference_is_preserved_and_blocks(self):
        report = self.evaluate(lambda _index, _query, _top_k: [{"source_id": "unrecognized", "chunk_id": "x"}])
        self.assertGreater(report["counts"]["invalid_result_evidence_count"], 0)
        self.assertEqual(report["acceptance_status"], "BLOCKED")
        self.assertTrue(report["failed_queries"])

    def test_duplicate_engine_results_are_recorded_and_blocked(self):
        def duplicate_runner(index, query, top_k):
            rows = index.search(query["query_text"], top_k=top_k)
            return rows[:1] + rows[:1] if rows else rows

        report = self.evaluate(duplicate_runner)
        self.assertGreater(report["counts"]["duplicate_result_count"], 0)
        self.assertEqual(report["acceptance_status"], "BLOCKED")

    def test_retrieval_failure_is_preserved_and_blocks_acceptance(self):
        target = next(
            query for query in self.evaluate()["per_query"]
            if query["category"] == "ai_agent_orchestration"
            and query["language"] == "ar"
        )
        def failing_runner(_index, query, _top_k):
            if query["query_id"] == target["query_id"]:
                raise RuntimeError("private details must not be serialized")
            return []

        report = self.evaluate(failing_runner)
        failed = next(item for item in report["per_query"] if item["query_id"] == target["query_id"])
        self.assertEqual(failed["status"], "RETRIEVAL_FAILED")
        self.assertEqual(report["acceptance_status"], "BLOCKED")
        self.assertNotIn("private details", render_report(report))

    def test_unanswerable_handling_and_not_measured_generation_metrics(self):
        report = self.evaluate()
        self.assertEqual(report["generation_metrics"], {
            "faithfulness": "NOT_MEASURED",
            "answer_relevance": "NOT_MEASURED",
            "citation_accuracy": "NOT_MEASURED",
        })
        unanswerable = report["breakdowns"]["by_answerability"]["UNANSWERABLE"]
        self.assertEqual(unanswerable["query_count"], 32)
        self.assertIn("unanswerable_empty_result_rate", unanswerable["metrics"])
        self.assertEqual(report["research_reference"]["classification"], "SPECULATIVE_FORECASTING_REFERENCE")
        self.assertEqual(report["research_reference"]["license_status"], "UNKNOWN")
        self.assertEqual(report["research_reference"]["content_ingestion"], "DENIED")

    def test_unanswerable_query_returning_evidence_is_retained_as_quality_failure(self):
        def false_positive_runner(index, query, _top_k):
            if query["expected_answerability"] == "UNANSWERABLE":
                return index.search("synthetic", top_k=1)
            return []

        report = self.evaluate(false_positive_runner)
        false_positive = next(
            row for row in report["per_query"]
            if row["expected_answerability"] == "UNANSWERABLE" and row["retrieved_chunk_ids"]
        )
        self.assertEqual(false_positive["status"], "QUALITY_FAILURE")
        self.assertIn("unanswerable_query_returned_evidence", false_positive["reason_codes"])

    def test_overlong_engine_response_is_bounded_and_blocks(self):
        def oversized_runner(index, _query, _top_k):
            result = index.search("synthetic", top_k=1)
            return result * 11

        report = self.evaluate(oversized_runner)
        self.assertGreater(report["counts"]["invalid_result_evidence_count"], 0)
        self.assertEqual(report["acceptance_status"], "BLOCKED")

    def test_quality_gate_failures_and_failed_queries_are_retained(self):
        report = self.evaluate()
        self.assertIn(report["acceptance_status"], {"PASS", "BELOW_TARGET", "BLOCKED"})
        self.assertTrue(all("outcome" in gate and "actual" in gate for gate in report["quality_gates"]))
        self.assertEqual(report["failed_quality_gates"], [
            gate["gate_id"] for gate in report["quality_gates"] if gate["outcome"] != "PASS"
        ])
        precision_gate = next(gate for gate in report["quality_gates"] if gate["gate_id"] == "precision_at_5")
        self.assertAlmostEqual(precision_gate["maximum_attainable"], 72 / (92 * 5))
        self.assertEqual(precision_gate["target_feasibility"], "UNATTAINABLE_UNDER_CURRENT_LABEL_DENSITY")
        self.assertTrue(all("query_id" in item and "reason_codes" in item for item in report["failed_queries"]))

    def test_cli_evaluates_only_explicit_synthetic_fixture_bytes(self):
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            paths = {
                "corpus": Path(directory) / "synthetic-corpus.jsonl",
                "queries": Path(directory) / "synthetic-queries.jsonl",
                "manifest": Path(directory) / "synthetic-manifest.json",
            }
            paths["corpus"].write_bytes(self.corpus_bytes)
            paths["queries"].write_bytes(self.query_bytes)
            paths["manifest"].write_bytes(self.manifest_bytes)
            argv = [
                "--corpus", str(paths["corpus"]), "--queries", str(paths["queries"]),
                "--manifest", str(paths["manifest"]),
            ]
            with mock.patch("sys.stdout", stdout), \
                    mock.patch("scripts.evaluate_synthetic_rag.APPROVED_DATASET_SHA256", self.synthetic_dataset_sha256):
                result = main(argv)
        self.assertNotEqual(result, 0)  # Synthetic quality/isolation failures remain visible.
        parsed = json.loads(stdout.getvalue())
        self.assertEqual(parsed["dataset"]["dataset_sha256"], self.synthetic_dataset_sha256)

    def test_default_cli_denies_frozen_evaluation_before_file_reads(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch("scripts.evaluate_synthetic_rag._read_local_file", side_effect=AssertionError("frozen input read")), \
                mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
            result = main([])
        self.assertEqual(result, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("sealed_evaluation_disabled", stderr.getvalue())

    def test_no_network_dependency(self):
        with mock.patch.object(socket, "create_connection", side_effect=AssertionError("network")), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            self.evaluate()


if __name__ == "__main__":
    unittest.main()
