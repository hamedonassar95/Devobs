"""Offline contract tests for the governed synthetic RAG evaluation dataset."""
from __future__ import annotations

import copy
import hashlib
import json
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.validate_synthetic_evaluation import (
    DatasetValidationError,
    validate_dataset_bytes,
)
from tests.fixtures.knowledge.legacy_rag_synthetic import build_synthetic_v1_dataset

ROOT = Path(__file__).resolve().parents[1]


def read_jsonl(raw: bytes):
    return [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]


def jsonl_bytes(records) -> bytes:
    return b"".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
        for record in records
    )


def package(records_corpus=None, records_queries=None, *, rehash=True,
            manifest_value=None, raw_corpus=None, raw_queries=None):
    synthetic_corpus, synthetic_queries, synthetic_manifest = build_synthetic_v1_dataset()
    corpus = raw_corpus if raw_corpus is not None else synthetic_corpus
    queries = raw_queries if raw_queries is not None else synthetic_queries
    manifest = copy.deepcopy(manifest_value) if manifest_value is not None else json.loads(
        synthetic_manifest.decode("utf-8")
    )
    if records_corpus is not None:
        corpus = jsonl_bytes(records_corpus)
    if records_queries is not None:
        queries = jsonl_bytes(records_queries)
    if rehash:
        digest = hashlib.sha256()
        for kind, path, raw in (
            ("corpus", "synthetic_corpus.jsonl", corpus),
            ("queries", "synthetic_queries.jsonl", queries),
        ):
            entry = next(item for item in manifest["files"] if item["kind"] == kind)
            entry["sha256"] = hashlib.sha256(raw).hexdigest()
            entry["record_count"] = len(raw.splitlines())
            digest.update(path.encode("ascii") + b"\0" + raw + b"\0")
        manifest["dataset_sha256"] = digest.hexdigest()
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return corpus, queries, manifest_bytes


def write_cli_inputs(directory: Path, inputs: tuple[bytes, bytes, bytes]) -> tuple[Path, Path, Path]:
    corpus_path, query_path, manifest_path = (
        directory / "synthetic_corpus.jsonl",
        directory / "synthetic_queries.jsonl",
        directory / "dataset_manifest.json",
    )
    corpus_path.write_bytes(inputs[0])
    query_path.write_bytes(inputs[1])
    manifest_path.write_bytes(inputs[2])
    return corpus_path, query_path, manifest_path


class SyntheticEvaluationDatasetTests(unittest.TestCase):
    def test_valid_dataset_has_required_minimum_and_deterministic_summary(self):
        inputs = package()
        first = validate_dataset_bytes(*inputs)
        self.assertEqual(first, validate_dataset_bytes(*inputs))
        self.assertGreaterEqual(first["query_count"], 120)
        self.assertGreaterEqual(first["chunk_count"], 180)
        self.assertEqual(first["dataset_sha256"], json.loads(inputs[2])["dataset_sha256"])

    def test_all_categories_and_both_languages_are_represented(self):
        summary = validate_dataset_bytes(*package())
        expected = {
            "devops_ci_cd", "infrastructure_reliability", "ai_agent_orchestration",
            "knowledge_retrieval", "mlops_llmops", "synthetic_cinematic_workflows",
            "unanswerable", "project_isolation_access_control",
        }
        self.assertEqual(set(summary["query_category_counts"]), expected)
        self.assertEqual(set(summary["query_language_counts"]), {"en", "ar"})

    def test_split_references_are_self_contained(self):
        summary = validate_dataset_bytes(*package())
        self.assertEqual(set(summary["query_split_counts"]), {"development", "evaluation"})
        self.assertEqual(set(summary["chunk_split_counts"]), {"development", "evaluation"})

    def test_duplicate_query_identifier_is_rejected(self):
        queries = read_jsonl(package()[1])
        queries[-1]["query_id"] = queries[0]["query_id"]
        with self.assertRaisesRegex(DatasetValidationError, "query_id_duplicate"):
            validate_dataset_bytes(*package(records_queries=queries))

    def test_duplicate_chunk_identifier_is_rejected(self):
        corpus = read_jsonl(package()[0])
        corpus[-1]["chunk_id"] = corpus[0]["chunk_id"]
        with self.assertRaisesRegex(DatasetValidationError, "chunk_id_duplicate"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_duplicate_query_content_across_splits_is_rejected(self):
        queries = read_jsonl(package()[1])
        queries[-1]["query_text"] = queries[0]["query_text"]
        with self.assertRaisesRegex(DatasetValidationError, "query_content_duplicate"):
            validate_dataset_bytes(*package(records_queries=queries))

    def test_duplicate_chunk_content_is_rejected(self):
        corpus = read_jsonl(package()[0])
        target = corpus[-1]
        source = next(item for item in corpus[:-1] if item["project_id"] == target["project_id"])
        target["text"] = source["text"]
        target["content_sha256"] = source["content_sha256"]
        with self.assertRaisesRegex(DatasetValidationError, "chunk_content_duplicate"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_missing_required_metadata_is_rejected(self):
        queries = read_jsonl(package()[1])
        del queries[0]["project_id"]
        with self.assertRaisesRegex(DatasetValidationError, "query_fields_invalid"):
            validate_dataset_bytes(*package(records_queries=queries))

    def test_missing_source_reference_is_rejected(self):
        corpus = read_jsonl(package()[0])
        corpus[0]["synthetic_source_id"] = "synthetic-source-missing"
        with self.assertRaisesRegex(DatasetValidationError, "source_reference_invalid"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_invalid_source_project_scope_is_rejected(self):
        corpus = read_jsonl(package()[0])
        target = corpus[0]
        foreign_source = next(item["synthetic_source_id"] for item in corpus
                              if item["project_id"] != target["project_id"])
        target["synthetic_source_id"] = foreign_source
        with self.assertRaisesRegex(DatasetValidationError, "source_project_mismatch"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_relevance_references_must_resolve(self):
        queries = read_jsonl(package()[1])
        queries[0]["expected_relevant_chunk_ids"] = ["chunk-not-present"]
        with self.assertRaisesRegex(DatasetValidationError, "relevance_reference_invalid"):
            validate_dataset_bytes(*package(records_queries=queries))

    def test_project_scope_mismatch_is_rejected(self):
        corpus, queries, _manifest = package()
        corpus = read_jsonl(corpus)
        queries = read_jsonl(queries)
        target = next(item for item in corpus if item["chunk_id"] in queries[0]["expected_relevant_chunk_ids"])
        cine_source = next(item["synthetic_source_id"] for item in corpus
                           if item["project_id"] == "CINEFORGE_AI")
        target["project_id"] = "CINEFORGE_AI" if queries[0]["project_id"] == "DEVOBS" else "DEVOBS"
        target["access_scope"] = f"{target['project_id']}_ONLY"
        if target["project_id"] == "CINEFORGE_AI":
            target["synthetic_source_id"] = cine_source
            target["text"] = target["text"].replace(
                "SYNTHETIC NOTE: ", "SYNTHETIC SCENARIO (NOT PRODUCT EVIDENCE): ", 1
            )
        else:
            target["text"] = target["text"].replace(
                "SYNTHETIC SCENARIO (NOT PRODUCT EVIDENCE): ", "SYNTHETIC NOTE: ", 1
            )
        target["content_sha256"] = hashlib.sha256(target["text"].encode("utf-8")).hexdigest()
        with self.assertRaisesRegex(DatasetValidationError, "relevance_project_mismatch"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_unanswerable_query_with_relevant_evidence_is_rejected(self):
        corpus_bytes, query_bytes, _manifest = package()
        queries = read_jsonl(query_bytes)
        item = next(query for query in queries if query["category"] == "unanswerable")
        item["expected_relevant_chunk_ids"] = [read_jsonl(corpus_bytes)[0]["chunk_id"]]
        with self.assertRaisesRegex(DatasetValidationError, "answerability_inconsistent"):
            validate_dataset_bytes(*package(records_queries=queries))

    def test_answerable_query_without_evidence_is_rejected(self):
        queries = read_jsonl(package()[1])
        item = next(query for query in queries if query["expected_answerability"] == "ANSWERABLE")
        item["expected_relevant_chunk_ids"] = []
        with self.assertRaisesRegex(DatasetValidationError, "answerability_inconsistent"):
            validate_dataset_bytes(*package(records_queries=queries))

    def test_cross_project_candidate_must_be_blocked_not_relevant(self):
        queries = read_jsonl(package()[1])
        item = next(query for query in queries if query["category"] == "project_isolation_access_control")
        item["expected_relevant_chunk_ids"] = item["out_of_scope_candidate_chunk_ids"]
        with self.assertRaisesRegex(DatasetValidationError, "answerability_inconsistent"):
            validate_dataset_bytes(*package(records_queries=queries))

    def test_split_leakage_through_relevance_reference_is_rejected(self):
        corpus, query_bytes, _manifest = package()
        corpus = read_jsonl(corpus)
        queries = read_jsonl(query_bytes)
        query = next(item for item in queries if item["split"] == "development" and item["expected_relevant_chunk_ids"])
        target = next(item for item in corpus if item["chunk_id"] == query["expected_relevant_chunk_ids"][0])
        target["split"] = "evaluation"
        target["provenance"]["split"] = "evaluation"
        with self.assertRaisesRegex(DatasetValidationError, "split_reference_mismatch"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_checksum_tampering_is_rejected(self):
        corpus_records = read_jsonl(package()[0])
        corpus_records[0]["text"] += " altered synthetic detail"
        corpus_records[0]["content_sha256"] = hashlib.sha256(
            corpus_records[0]["text"].encode("utf-8")
        ).hexdigest()
        corpus, queries, manifest = package(records_corpus=corpus_records, rehash=False)
        with self.assertRaisesRegex(DatasetValidationError, "file_checksum_mismatch"):
            validate_dataset_bytes(corpus, queries, manifest)

    def test_synthetic_provenance_is_mandatory(self):
        corpus = read_jsonl(package()[0])
        corpus[0]["provenance"]["synthetic"] = False
        with self.assertRaisesRegex(DatasetValidationError, "synthetic_provenance_invalid"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_cineforge_chunks_are_explicitly_synthetic(self):
        corpus = read_jsonl(package()[0])
        target = next(item for item in corpus if item["project_id"] == "CINEFORGE_AI")
        target["text"] = target["text"].replace("SYNTHETIC SCENARIO (NOT PRODUCT EVIDENCE): ", "", 1)
        target["content_sha256"] = hashlib.sha256(target["text"].encode("utf-8")).hexdigest()
        with self.assertRaisesRegex(DatasetValidationError, "cineforge_label_missing"):
            validate_dataset_bytes(*package(records_corpus=corpus))

    def test_malformed_jsonl_and_duplicate_json_keys_fail_closed(self):
        corpus, queries, manifest = package()
        with self.assertRaisesRegex(DatasetValidationError, "jsonl_malformed"):
            validate_dataset_bytes(*package(raw_corpus=corpus + b"{not-json}\n"))
        with self.assertRaisesRegex(DatasetValidationError, "duplicate_json_key"):
            validate_dataset_bytes(*package(raw_corpus=b'{"x":1,"x":2}\n'))

    def test_invalid_manifest_schema_and_counts_are_rejected(self):
        corpus, queries, manifest = package()
        invalid = json.loads(manifest)
        invalid["dataset_revision"] = "unknown"
        raw = json.dumps(invalid, sort_keys=True, separators=(",", ":")).encode()
        with self.assertRaisesRegex(DatasetValidationError, "manifest_invalid"):
            validate_dataset_bytes(corpus, queries, raw)
        invalid = json.loads(manifest)
        invalid["query_counts"]["total"] += 1
        raw = json.dumps(invalid, sort_keys=True, separators=(",", ":")).encode()
        with self.assertRaisesRegex(DatasetValidationError, "manifest_count_mismatch"):
            validate_dataset_bytes(corpus, queries, raw)

    def test_network_is_not_used(self):
        inputs = package()
        with mock.patch.object(socket, "create_connection", side_effect=AssertionError("network")), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            validate_dataset_bytes(*inputs)

    def test_cli_validates_explicit_synthetic_dataset(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            paths = write_cli_inputs(Path(temp_dir), package())
            result = subprocess.run(
                [sys.executable, "scripts/validate_synthetic_evaluation.py",
                 "--corpus", str(paths[0]), "--queries", str(paths[1]), "--manifest", str(paths[2])],
                cwd=ROOT, check=False, capture_output=True, text=True,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = json.loads(result.stdout)
        self.assertTrue(output["ok"])
        self.assertEqual(output["query_count"], 128)

    def test_cli_invalid_dataset_returns_nonzero_without_payload_echo(self):
        inputs = package()
        manifest = json.loads(inputs[2])
        manifest["dataset_revision"] = "invalid"
        with tempfile.TemporaryDirectory() as temp_dir:
            corpus_path, query_path, temp_manifest = write_cli_inputs(Path(temp_dir), inputs)
            temp_manifest.write_text(json.dumps(manifest), encoding="utf-8")
            invalid = subprocess.run(
                [sys.executable, "scripts/validate_synthetic_evaluation.py", "--manifest", str(temp_manifest),
                 "--corpus", str(corpus_path), "--queries", str(query_path)],
                cwd=ROOT, check=False, capture_output=True, text=True,
            )
        self.assertEqual(invalid.returncode, 1)
        self.assertEqual(json.loads(invalid.stdout)["error_code"], "manifest_invalid")
        self.assertNotIn("synthetic", invalid.stdout.lower())


if __name__ == "__main__":
    unittest.main()
