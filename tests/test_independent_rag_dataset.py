"""Offline contract tests for independent RAG evaluation dataset v2."""

from __future__ import annotations

import copy
import json
import socket
import unittest
from unittest import mock

from scripts import validate_independent_rag_dataset as dataset
from scripts import check_knowledge_source_policy as ki0_policy
from tests.fixtures.knowledge.independent_rag_synthetic import build_synthetic_dataset


class IndependentDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = build_synthetic_dataset()
        cls.corpus_bytes = cls.fixture["corpus_bytes"]
        cls.query_bytes = cls.fixture["query_bytes"]
        cls.manifest_bytes = cls.fixture["manifest_bytes"]
        cls.manifest = dataset.parse_json_bytes(cls.manifest_bytes, "manifest_invalid")
        cls.corpus = dataset.parse_jsonl_bytes(cls.corpus_bytes, "corpus")
        cls.queries = dataset.parse_jsonl_bytes(cls.query_bytes, "queries")
        cls.metric_contract, cls.metric_schema = dataset.load_reference_metric_contract()

    def assertDatasetRejected(self, manifest, corpus, queries, code):
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.validate_records(manifest, corpus, queries)
        self.assertEqual(raised.exception.code, code)

    def test_independent_synthetic_dataset_validates_without_running_retrieval(self):
        result = dataset.validate_dataset_bytes(self.corpus_bytes, self.query_bytes, self.manifest_bytes)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["query_count"], 160)
        self.assertEqual(result["chunk_count"], 240)
        self.assertFalse(result["retrieval_evaluation_performed"])
        self.assertFalse(result["sealed_split_tuning_performed"])
        self.assertEqual(result["acceptance_status"], "PENDING_HUMAN_REVIEW")

    def test_dataset_is_deterministic_and_balanced(self):
        first = dataset.validate_dataset_bytes(self.corpus_bytes, self.query_bytes, self.manifest_bytes)
        second = dataset.validate_dataset_bytes(self.corpus_bytes, self.query_bytes, self.manifest_bytes)
        self.assertEqual(first, second)
        self.assertEqual(first["query_counts"]["by_language"], {"ar": 80, "en": 80})
        self.assertEqual(first["query_counts"]["by_project"], {"CINEFORGE_AI": 80, "DEVOBS": 80})
        self.assertEqual(first["query_counts"]["by_split"], {"development": 80, "sealed_evaluation": 80})
        self.assertEqual(first["chunk_counts"]["by_split"], {"development": 120, "sealed_evaluation": 120})

    def test_category_distribution_and_difficulty_classes_are_present(self):
        categories = dataset.CATEGORIES
        counts = {category: sum(q["category"] == category for q in self.queries) for category in categories}
        self.assertEqual(counts, {category: 20 for category in categories})
        self.assertTrue(any(q["difficulty"] == "ambiguous" for q in self.queries))
        self.assertTrue(any(q["expected_behavior"] == "REQUEST_CLARIFICATION" for q in self.queries))
        self.assertTrue(any(q["expected_behavior"] == "ABSTAIN_NO_EVIDENCE" for q in self.queries))
        self.assertTrue(any(q["expected_behavior"] == "ABSTAIN_PROJECT_SCOPE" for q in self.queries))

    def test_ki0_policy_validator_is_reused_for_each_synthetic_source(self):
        with mock.patch.object(dataset, "validate_policy", wraps=ki0_policy.validate_policy) as validate:
            dataset.validate_dataset_bytes(self.corpus_bytes, self.query_bytes, self.manifest_bytes)
        self.assertEqual(validate.call_count, len(self.manifest["sources"]))
        self.assertTrue(all(source["policy"]["source_type"] == "synthetic_fixture"
                            for source in self.manifest["sources"]))

    def test_canonical_metric_thresholds_are_reused_and_pending(self):
        reference = self.metric_contract["proposed_acceptance"]
        contract = self.manifest["metric_contract"]
        self.assertEqual(contract["acceptance_criteria"], reference["criteria"])
        self.assertEqual(contract["contract_version"], "devobs-rag-metrics-v2.0.0")
        self.assertEqual(contract["approval_status"], "PENDING_HUMAN_REVIEW")
        self.assertFalse(contract["active"])
        for split in dataset.SPLITS:
            self.assertTrue(all(item["status"] == "FEASIBLE"
                                for item in contract["feasibility"][split]["criteria"]))
        for project in dataset.PROJECTS:
            for split in dataset.SPLITS:
                self.assertTrue(all(
                    item["status"] == "FEASIBLE"
                    for item in contract["feasibility"]["by_project"][project][split]["criteria"]
                ))

    def test_metric_feasibility_uses_fixed_k_population_and_unanswerable_denominator(self):
        queries = [
            {"expected_answerability": "ANSWERABLE", "expected_relevant_chunk_ids": ["c1"]},
            {"expected_answerability": "ANSWERABLE", "expected_relevant_chunk_ids": ["c2", "c3"]},
            {"expected_answerability": "UNANSWERABLE", "expected_relevant_chunk_ids": []},
        ]
        result = dataset.compute_metric_feasibility(queries, self.metric_contract["proposed_acceptance"]["criteria"])
        self.assertEqual(result["query_count"], 3)
        self.assertEqual(result["answerable_query_count"], 2)
        self.assertEqual(result["unanswerable_query_count"], 1)
        self.assertEqual(result["oracle_precision_at_5_upper_bound_exact"], "1/5")
        self.assertEqual(result["recall_at_5_upper_bound_exact"], "1/1")

    def test_unsupported_criterion_target_is_rejected_as_infeasible(self):
        criteria = copy.deepcopy(self.metric_contract["proposed_acceptance"]["criteria"])
        criteria[0]["threshold"] = 1.01
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.compute_metric_feasibility(self.queries[:20], criteria)
        self.assertEqual(raised.exception.code, "metric_target_invalid")

    def test_unknown_query_difficulty_is_rejected_without_echoing_input(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        queries[0]["difficulty"] = ["untrusted", "payload"]
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.validate_records(manifest, corpus, queries)
        self.assertEqual(raised.exception.code, "query_metadata_invalid")
        self.assertNotIn("untrusted", str(raised.exception))

    def test_cli_rejects_arbitrary_dataset_paths(self):
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.validate_dataset_paths(dataset.ROOT / "tests")
        self.assertEqual(raised.exception.code, "dataset_path_invalid")

    def test_bundle_file_hash_mismatch_is_rejected(self):
        changed = bytearray(self.corpus_bytes)
        changed[0] ^= 1
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.validate_dataset_bytes(bytes(changed), self.query_bytes, self.manifest_bytes)
        self.assertIn(raised.exception.code, {
            "jsonl_malformed", "corpus_record_invalid", "dataset_fingerprint_mismatch", "file_fingerprint_mismatch",
        })

    def test_relevance_references_stay_inside_project_and_split(self):
        by_id = {chunk["chunk_id"]: chunk for chunk in self.corpus}
        for query in self.queries:
            for chunk_id in query["expected_relevant_chunk_ids"]:
                chunk = by_id[chunk_id]
                self.assertEqual(chunk["project_id"], query["project_id"])
                self.assertEqual(chunk["split"], query["split"])

    def test_cross_project_candidates_are_explicitly_out_of_scope(self):
        by_id = {chunk["chunk_id"]: chunk for chunk in self.corpus}
        challenges = [q for q in self.queries if q["expected_behavior"] == "ABSTAIN_PROJECT_SCOPE"]
        self.assertTrue(challenges)
        for query in challenges:
            self.assertNotEqual(query["scope_challenge_project_id"], query["project_id"])
            self.assertTrue(query["out_of_scope_candidate_chunk_ids"])
            for chunk_id in query["out_of_scope_candidate_chunk_ids"]:
                candidate = by_id[chunk_id]
                self.assertEqual(candidate["project_id"], query["scope_challenge_project_id"])
                self.assertEqual(candidate["split"], query["split"])
                self.assertNotIn(chunk_id, query["expected_relevant_chunk_ids"])

    def test_inconsistent_answerability_fails_closed(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        query = next(q for q in queries if q["expected_answerability"] == "UNANSWERABLE")
        query["expected_relevant_chunk_ids"] = [corpus[0]["chunk_id"]]
        self.assertDatasetRejected(manifest, corpus, queries, "answerability_labels_invalid")

    def test_cross_split_relevance_reference_fails_closed(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        query = next(q for q in queries if q["split"] == "development" and q["expected_relevant_chunk_ids"])
        foreign = next(c for c in corpus if c["split"] == "sealed_evaluation"
                       and c["project_id"] == query["project_id"])
        query["expected_relevant_chunk_ids"] = [foreign["chunk_id"]]
        self.assertDatasetRejected(manifest, corpus, queries, "relevance_scope_mismatch")

    def test_cross_project_relevance_reference_fails_closed(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        query = next(q for q in queries if q["expected_relevant_chunk_ids"])
        foreign = next(c for c in corpus if c["split"] == query["split"]
                       and c["project_id"] != query["project_id"])
        query["expected_relevant_chunk_ids"] = [foreign["chunk_id"]]
        self.assertDatasetRejected(manifest, corpus, queries, "relevance_scope_mismatch")

    def test_duplicate_query_id_is_rejected(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        queries[1]["query_id"] = queries[0]["query_id"]
        self.assertDatasetRejected(manifest, corpus, queries, "query_id_duplicate")

    def test_duplicate_chunk_id_is_rejected(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        corpus[1]["chunk_id"] = corpus[0]["chunk_id"]
        self.assertDatasetRejected(manifest, corpus, queries, "chunk_id_duplicate")

    def test_duplicate_and_near_duplicate_texts_are_rejected(self):
        texts = [
            "Synthetic audit marker for shard review id=NX-8837 holds the release seal closed.",
            "Synthetic audit marker for shard review id=NX-8837 holds the release seal closed!",
        ]
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.check_text_uniqueness(texts, "query_text_duplicate")
        self.assertIn(raised.exception.code, {"query_text_duplicate", "query_text_near_duplicate"})

    def test_near_duplicate_threshold_is_documented_and_bounded(self):
        self.assertGreaterEqual(dataset.NEAR_DUPLICATE_RATIO, 0.90)
        self.assertLess(dataset.NEAR_DUPLICATE_RATIO, 1.0)
        self.assertLessEqual(dataset.MAX_NEAR_DUPLICATE_COMPARISONS, 100_000)

    def test_invalid_chunk_content_hash_is_rejected(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        corpus[0]["content_sha256"] = "0" * 64
        self.assertDatasetRejected(manifest, corpus, queries, "chunk_content_hash_mismatch")

    def test_invalid_source_policy_fails_closed(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        manifest["sources"][0]["policy"]["approval_status"] = "PENDING"
        self.assertDatasetRejected(manifest, corpus, queries, "source_policy_invalid")

    def test_source_policy_hash_must_match_its_synthetic_chunk_group(self):
        manifest, corpus, queries = map(copy.deepcopy, (self.manifest, self.corpus, self.queries))
        manifest["sources"][0]["policy"]["content_sha256"] = "0" * 64
        self.assertDatasetRejected(manifest, corpus, queries, "source_content_hash_mismatch")

    def test_metric_feasibility_rejects_a_population_without_answerable_queries(self):
        queries = [{"expected_answerability": "UNANSWERABLE", "expected_relevant_chunk_ids": []}]
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.compute_metric_feasibility(queries, self.metric_contract["proposed_acceptance"]["criteria"])
        self.assertEqual(raised.exception.code, "metric_query_population_invalid")

    def test_sealed_split_has_no_cross_split_content_or_prompt_leakage(self):
        for records, field in ((self.corpus, "text"), (self.queries, "query_text")):
            by_split = {split: {dataset.normalize_for_duplicate_check(r[field])
                                for r in records if r["split"] == split}
                        for split in dataset.SPLITS}
            self.assertTrue(by_split["development"].isdisjoint(by_split["sealed_evaluation"]))

    def test_cineforge_records_are_labeled_synthetic_not_product_evidence(self):
        cineforge_chunks = [c for c in self.corpus if c["project_id"] == "CINEFORGE_AI"]
        cineforge_queries = [q for q in self.queries if q["project_id"] == "CINEFORGE_AI"]
        self.assertEqual(len(cineforge_chunks), 120)
        self.assertEqual(len(cineforge_queries), 80)
        self.assertTrue(all(c["provenance"].startswith("SYNTHETIC")
                            and "NOT VERIFIED" in c["provenance"] for c in cineforge_chunks))
        self.assertTrue(all("SYNTHETIC FIXTURE" in c["text"] for c in cineforge_chunks))
        self.assertTrue(all(q["query_text"].startswith("SYNTHETIC CINEFORGE-AI fixture")
                            for q in cineforge_queries))

    def test_dataset_metadata_denies_external_content_and_paid_apis(self):
        self.assertTrue(self.manifest["synthetic_only"])
        self.assertFalse(self.manifest["external_content_included"])
        self.assertEqual(self.manifest["external_ingestion_permission"], "DENIED")
        self.assertFalse(self.manifest["copyrighted_content_included"])
        self.assertFalse(self.manifest["embeddings_included"])
        self.assertFalse(self.manifest["paid_api_calls_made"])

    def test_dataset_fingerprints_are_reproducible(self):
        first = dataset.fingerprint_dataset(self.corpus_bytes, self.query_bytes)
        second = dataset.fingerprint_dataset(self.corpus_bytes, self.query_bytes)
        self.assertEqual(first, second)
        self.assertEqual(first, self.manifest["dataset_sha256"])

    def test_schema_and_record_versions_are_explicit(self):
        self.assertEqual(self.manifest["schema_version"], 1)
        self.assertEqual(self.manifest["dataset_revision"], "2026-11-29-v2")
        self.assertEqual(set(self.manifest), dataset.MANIFEST_FIELDS)

    def test_ki3_historical_fingerprints_are_unchanged_by_byte_only_check(self):
        result = dataset.verify_historical_fingerprints()
        self.assertEqual(result["dataset_sha256"], dataset.HISTORICAL_DATASET_SHA256)
        self.assertEqual(result["historical_report_sha256"], dataset.HISTORICAL_REPORT_SHA256)

    def test_frozen_v1_v2_artifacts_are_verified_by_bytes_only(self):
        with mock.patch.object(dataset, "parse_json_bytes", side_effect=AssertionError("must remain byte-only")), \
                mock.patch.object(dataset, "parse_jsonl_bytes", side_effect=AssertionError("must remain byte-only")):
            fingerprints = dataset.verify_evaluation_artifact_fingerprints()
        self.assertEqual(fingerprints["v1_dataset_sha256"], "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9")
        self.assertEqual(fingerprints["v1_report_sha256"], "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6")
        self.assertEqual(fingerprints["v2_dataset_sha256"], "9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e")
        self.assertEqual(fingerprints["v2_development_report_sha256"], "979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38")

    def test_validator_does_not_require_network(self):
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network attempted")):
            self.assertEqual(
                dataset.validate_dataset_bytes(self.corpus_bytes, self.query_bytes, self.manifest_bytes)["status"],
                "PASS",
            )

    def test_invalid_byte_inputs_fail_with_sanitized_codes(self):
        with self.assertRaises(dataset.DatasetValidationError) as malformed:
            dataset.parse_json_bytes(b"{", "json_malformed")
        self.assertEqual(malformed.exception.code, "json_malformed")
        with self.assertRaises(dataset.DatasetValidationError) as duplicate_key:
            dataset.parse_json_bytes(b'{"x":1,"x":2}', "manifest_invalid")
        self.assertEqual(duplicate_key.exception.code, "duplicate_json_key")
        with self.assertRaises(dataset.DatasetValidationError) as invalid_utf8:
            dataset.parse_json_bytes(b"\xff", "jsonl_malformed")
        self.assertEqual(invalid_utf8.exception.code, "jsonl_malformed")

    def test_noncanonical_jsonl_serialization_is_rejected(self):
        first, *rest = self.corpus_bytes[:-1].split(b"\n")
        noncanonical = b" " + first + b"\n" + b"\n".join(rest) + b"\n"
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.parse_jsonl_bytes(noncanonical, "corpus")
        self.assertEqual(raised.exception.code, "jsonl_noncanonical")

    def test_oversized_input_is_rejected_before_json_parsing(self):
        with self.assertRaises(dataset.DatasetValidationError) as raised:
            dataset.validate_dataset_bytes(b"x" * (dataset.MAX_JSONL_BYTES + 1), b"", b"{}")
        self.assertEqual(raised.exception.code, "jsonl_size_invalid")


if __name__ == "__main__":
    unittest.main()
