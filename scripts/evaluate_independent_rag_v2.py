#!/usr/bin/env python3
"""Run the deterministic, development-only independent RAG V2 benchmark.

This offline diagnostic reuses the KI-3 BM25 engine and KI evaluation
contracts. It does not execute the sealed partition, generate answers,
authorize runtime access, activate thresholds, or grant deployment approval.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import os
import platform
from fractions import Fraction
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

try:
    from scripts import evaluate_synthetic_rag as ki3
    from scripts import validate_independent_rag_dataset as dataset_validator
    from scripts.evaluate_knowledge_decision_gateway import (
        EvaluationError as DevelopmentPartitionError,
        _check_dev_records,
        parse_development_jsonl,
    )
    from scripts.knowledge_retrieval import build_index
except ModuleNotFoundError:  # Direct script invocation from scripts/.
    import evaluate_synthetic_rag as ki3
    import validate_independent_rag_dataset as dataset_validator
    from evaluate_knowledge_decision_gateway import (
        EvaluationError as DevelopmentPartitionError,
        _check_dev_records,
        parse_development_jsonl,
    )
    from knowledge_retrieval import build_index


ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "knowledge" / "evaluation" / "v2"
CORPUS_PATH = DATASET_DIR / "synthetic_corpus.jsonl"
QUERIES_PATH = DATASET_DIR / "synthetic_queries.jsonl"
MANIFEST_PATH = DATASET_DIR / "dataset_manifest.json"
METRIC_CONTRACT_PATH = ROOT / "knowledge" / "evaluation" / "metric_contract.json"
REPORT_PATH = DATASET_DIR / "reports" / "development-baseline.json"

EXPECTED_DATASET_SHA256 = "9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e"
EXPECTED_V1_DATASET_SHA256 = "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9"
EXPECTED_V1_REPORT_SHA256 = "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6"
EXPECTED_V2_DEVELOPMENT_REPORT_SHA256 = "979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38"
METRIC_CONTRACT_VERSION = "devobs-rag-metrics-v2.0.0"
SOURCE_COMMIT_SHA = "c4644b44abb3ba36af8293536511174470b4ad9a"
REPORT_SCHEMA_VERSION = 1
DEVELOPMENT_SPLIT = "development"
EXPECTED_DEVELOPMENT_QUERY_COUNT = 80
EXPECTED_DEVELOPMENT_CHUNK_COUNT = 120
EXPECTED_QUERY_COUNT = 160
EXPECTED_CHUNK_COUNT = 240
TOP_K = 10
K_VALUES = (1, 3, 5, 10)
PROJECT_SCOPES = ki3.PROJECT_SCOPES


class BenchmarkError(ValueError):
    """Fixed error identifiers; never echo supplied records or contents."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise BenchmarkError(code)


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        _fail("report_serialization_invalid")


def _read_bundle_file(path: Path, limit: int, error_code: str) -> bytes:
    try:
        raw = dataset_validator._read_regular_file(path, limit, error_code)
    except dataset_validator.DatasetValidationError as exc:
        _fail(exc.code)
    except DevelopmentPartitionError as exc:
        _fail(exc.code)
    return raw


def load_dataset_bundle(dataset_dir: Path = DATASET_DIR) -> dict[str, Any]:
    """Hash the complete bundle but decode and return development rows only.

    Sealed JSONL lines remain opaque bytes. They are not passed to a JSON
    decoder, retrieval index, scorer, evaluator, calibration step, or report.
    """
    if (not isinstance(dataset_dir, Path) or dataset_dir.is_symlink()
            or dataset_dir.resolve(strict=False) != DATASET_DIR.resolve(strict=False)):
        _fail("dataset_path_invalid")
    manifest_bytes = _read_bundle_file(MANIFEST_PATH, dataset_validator.MAX_MANIFEST_BYTES, "manifest_unavailable")
    corpus_bytes = _read_bundle_file(CORPUS_PATH, dataset_validator.MAX_JSONL_BYTES, "corpus_unavailable")
    query_bytes = _read_bundle_file(QUERIES_PATH, dataset_validator.MAX_JSONL_BYTES, "queries_unavailable")
    try:
        dataset_sha256 = dataset_validator.verify_dataset_fingerprint_bytes(corpus_bytes, query_bytes)
        manifest = dataset_validator.parse_json_bytes(manifest_bytes, "manifest_invalid")
        if type(manifest) is not dict or type(manifest.get("files")) is not list:
            _fail("manifest_invalid")
        files_by_path = {
            item.get("path"): item for item in manifest["files"] if type(item) is dict
        }
        for filename, raw, kind, count in (
            ("synthetic_corpus.jsonl", corpus_bytes, "corpus", EXPECTED_CHUNK_COUNT),
            ("synthetic_queries.jsonl", query_bytes, "queries", EXPECTED_QUERY_COUNT),
        ):
            metadata = files_by_path.get(filename)
            if (type(metadata) is not dict or metadata.get("kind") != kind
                    or metadata.get("record_count") != count
                    or metadata.get("sha256") != hashlib.sha256(raw).hexdigest()
                    or len(raw.splitlines()) != count):
                _fail("manifest_file_fingerprint_invalid")
        corpus = parse_development_jsonl(corpus_bytes, "corpus")
        queries = parse_development_jsonl(query_bytes, "queries")
        _check_dev_records(manifest, corpus, queries)
        v1_fingerprints = dataset_validator.verify_historical_fingerprints()
    except dataset_validator.DatasetValidationError as exc:
        _fail(exc.code)
    if dataset_sha256 != EXPECTED_DATASET_SHA256:
        _fail("dataset_fingerprint_mismatch")
    if v1_fingerprints != {
        "dataset_sha256": EXPECTED_V1_DATASET_SHA256,
        "historical_report_sha256": EXPECTED_V1_REPORT_SHA256,
    }:
        _fail("historical_v1_fingerprint_mismatch")
    v2_report_bytes = _read_bundle_file(
        REPORT_PATH, dataset_validator.MAX_HISTORICAL_REPORT_BYTES, "v2_report_unavailable",
    )
    v2_report_sha256 = hashlib.sha256(v2_report_bytes).hexdigest()
    if v2_report_sha256 != EXPECTED_V2_DEVELOPMENT_REPORT_SHA256:
        _fail("historical_v2_report_fingerprint_mismatch")
    contract_bytes = _read_bundle_file(METRIC_CONTRACT_PATH, dataset_validator.MAX_CONTRACT_BYTES,
                                       "metric_contract_unavailable")
    return {
        "manifest": manifest,
        "corpus": corpus,
        "queries": queries,
        "dataset_sha256": dataset_sha256,
        "metric_contract_sha256": hashlib.sha256(contract_bytes).hexdigest(),
        "v1_fingerprints": v1_fingerprints,
        "v2_development_report_sha256": v2_report_sha256,
        "development_evidence_sha256": development_evidence_fingerprint(corpus, queries),
    }


def development_evidence_fingerprint(
    corpus: Sequence[dict[str, Any]], queries: Sequence[dict[str, Any]],
) -> str:
    """Fingerprint only the parsed development rows used by the evaluator."""
    return hashlib.sha256(_canonical_json({"corpus": list(corpus), "queries": list(queries)})).hexdigest()


def _validate_bundle(bundle: Any) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    if type(bundle) is not dict:
        _fail("dataset_bundle_invalid")
    manifest, corpus, queries = bundle.get("manifest"), bundle.get("corpus"), bundle.get("queries")
    if type(manifest) is not dict or type(corpus) is not list or type(queries) is not list:
        _fail("dataset_bundle_invalid")
    if bundle.get("dataset_sha256") != EXPECTED_DATASET_SHA256:
        _fail("dataset_fingerprint_mismatch")
    if manifest.get("dataset_sha256") != EXPECTED_DATASET_SHA256:
        _fail("dataset_fingerprint_mismatch")
    contract_meta = manifest.get("metric_contract")
    if type(contract_meta) is not dict:
        _fail("metric_contract_version_invalid")
    if contract_meta.get("contract_version") != METRIC_CONTRACT_VERSION:
        _fail("metric_contract_version_invalid")
    if (contract_meta.get("approval_status") != "PENDING_HUMAN_REVIEW"
            or contract_meta.get("active") is not False):
        _fail("metric_contract_approval_state_invalid")
    contract_sha256 = bundle.get("metric_contract_sha256")
    if (type(contract_sha256) is not str or len(contract_sha256) != 64
            or any(char not in "0123456789abcdef" for char in contract_sha256)):
        _fail("metric_contract_fingerprint_invalid")
    if bundle.get("v1_fingerprints") != {
        "dataset_sha256": EXPECTED_V1_DATASET_SHA256,
        "historical_report_sha256": EXPECTED_V1_REPORT_SHA256,
    }:
        _fail("historical_v1_fingerprint_mismatch")
    if bundle.get("v2_development_report_sha256") != EXPECTED_V2_DEVELOPMENT_REPORT_SHA256:
        _fail("historical_v2_report_fingerprint_mismatch")
    if (len(queries) != EXPECTED_DEVELOPMENT_QUERY_COUNT
            or len(corpus) != EXPECTED_DEVELOPMENT_CHUNK_COUNT):
        _fail("development_partition_count_invalid")
    if any(type(row) is not dict for row in corpus + queries):
        _fail("dataset_record_invalid")
    if any(row.get("split") != DEVELOPMENT_SPLIT for row in corpus + queries):
        _fail("mixed_partition_input_denied")
    evidence_hash = bundle.get("development_evidence_sha256")
    if (type(evidence_hash) is not str
            or evidence_hash != development_evidence_fingerprint(corpus, queries)):
        _fail("development_evidence_fingerprint_mismatch")
    query_ids = [row.get("query_id") for row in queries]
    chunk_ids = [row.get("chunk_id") for row in corpus]
    if (any(type(item) is not str or not item for item in query_ids + chunk_ids)
            or len(query_ids) != len(set(query_ids)) or len(chunk_ids) != len(set(chunk_ids))):
        _fail("development_identifier_invalid")
    return manifest, corpus, queries


def _round(value: float | None) -> float | None:
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        _fail("metric_value_invalid")
    return round(float(value), 12)


def calculate_group_metrics(
    queries: Sequence[dict[str, Any]],
    corpus_chunks: Sequence[dict[str, Any]],
    retrieval_rows: Sequence[dict[str, Any]],
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Validate synthetic scope and calculate contract-compatible metrics."""
    try:
        normalized = ki3.compute_precision_contract_metrics(
            queries, corpus_chunks, retrieval_rows, k=5,
            split=DEVELOPMENT_SPLIT, project_id=project_id,
        )
    except ki3.RAGEvaluationError as exc:
        _fail(exc.code)
    oracle_precision_fraction = Fraction(normalized["theoretical_upper_bound_exact"])
    oracle_slot_count = oracle_precision_fraction * len(queries) * 5
    if oracle_slot_count.denominator != 1:
        _fail("oracle_slot_count_invalid")
    query_by_id = {query["query_id"]: query for query in queries}
    row_by_id = {row["query_id"]: row for row in retrieval_rows}
    scored: dict[str, dict[str, Any]] = {}
    for query_id, query in query_by_id.items():
        row = row_by_id[query_id]
        try:
            scored[query_id] = ki3.score_retrieval(
                row["retrieved_chunk_ids"], set(query["expected_relevant_chunk_ids"]),
            )
        except ki3.RAGEvaluationError as exc:
            _fail(exc.code)

    answerable = [query for query in queries if query["expected_answerability"] == "ANSWERABLE"]
    unanswerable = [query for query in queries if query["expected_answerability"] == "UNANSWERABLE"]
    metrics: dict[str, Any] = {}
    for k in K_VALUES:
        for metric_name in ("precision", "recall", "hit_rate"):
            key = f"{metric_name}_at_{k}"
            eligible = list(queries) if metric_name == "precision" else answerable
            values = [scored[q["query_id"]]["metrics"][key] for q in eligible
                      if scored[q["query_id"]]["metrics"][key] is not None]
            metrics[key] = {
                "value": _round(sum(values) / len(values)) if values else None,
                "denominator": len(values),
                "status": "MEASURED" if values else "NOT_APPLICABLE",
            }
    for key in ("mrr", "ndcg_at_5"):
        values = [scored[q["query_id"]]["metrics"][key] for q in answerable
                  if scored[q["query_id"]]["metrics"][key] is not None]
        metrics[key] = {
            "value": _round(sum(values) / len(values)) if values else None,
            "denominator": len(values),
            "status": "MEASURED" if values else "NOT_APPLICABLE",
        }
    metrics["normalized_precision_at_5"] = {
        "value": normalized["normalized_precision_at_k"],
        "exact": normalized["normalized_precision_exact"],
        "numerator": normalized["micro_relevant_retrieval_count"]
        if normalized["normalized_precision_exact"] else None,
        "denominator": oracle_slot_count.numerator if normalized["normalized_precision_exact"] else 0,
        "normalized_relevant_hit_count": normalized["micro_relevant_retrieval_count"],
        "oracle_relevant_slot_count": oracle_slot_count.numerator,
        "oracle_precision_at_5": normalized["oracle_macro_precision_at_k"],
        "raw_macro_precision_at_5": normalized["measured_macro_precision_at_k"],
        "status": normalized["normalization_status"],
        "aggregation": normalized["aggregation"],
    }
    returned_by_query = {query_id: row_by_id[query_id]["retrieved_chunk_ids"] for query_id in query_by_id}
    nonempty_count = sum(bool(value) for value in returned_by_query.values())
    relevant_covered = sum(
        any(item in set(query["expected_relevant_chunk_ids"])
            for item in returned_by_query[query["query_id"]])
        for query in answerable
    )
    unanswerable_empty = sum(not returned_by_query[q["query_id"]] for q in unanswerable)
    abstention_required = [query for query in unanswerable if query.get("expected_behavior") in {
        "ABSTAIN_NO_EVIDENCE", "ABSTAIN_PROJECT_SCOPE",
    }]
    clarification_required = [query for query in unanswerable
                              if query.get("expected_behavior") == "REQUEST_CLARIFICATION"]
    correctly_abstained = sum(not returned_by_query[q["query_id"]] for q in abstention_required)
    abstention_false_positive = len(abstention_required) - correctly_abstained
    clarification_with_results = sum(bool(returned_by_query[q["query_id"]]) for q in clarification_required)
    metrics["retrieval_coverage"] = {
        "value": _round(nonempty_count / len(queries)) if queries else None,
        "numerator": nonempty_count,
        "denominator": len(queries),
        "status": "MEASURED" if queries else "NOT_APPLICABLE",
    }
    metrics["answerable_retrieval_coverage"] = {
        "value": _round(sum(bool(returned_by_query[q["query_id"]]) for q in answerable) / len(answerable))
        if answerable else None,
        "numerator": sum(bool(returned_by_query[q["query_id"]]) for q in answerable),
        "denominator": len(answerable),
        "status": "MEASURED" if answerable else "NOT_APPLICABLE",
    }
    metrics["relevant_retrieval_coverage"] = {
        "value": _round(relevant_covered / len(answerable)) if answerable else None,
        "numerator": relevant_covered,
        "denominator": len(answerable),
        "status": "MEASURED" if answerable else "NOT_APPLICABLE",
    }
    return {
        "query_count": len(queries),
        "answerable_query_count": len(answerable),
        "unanswerable_query_count": len(unanswerable),
        "empty_result_query_count": len(queries) - nonempty_count,
        "invalid_result_evidence_count": sum(
            row.get("status") == "EVIDENCE_OR_ISOLATION_FAILURE" for row in retrieval_rows
        ),
        "metrics": metrics,
        "unanswerable_behavior": {
            "query_count": len(unanswerable),
            "empty_result_count": unanswerable_empty,
            "any_retrieval_count": len(unanswerable) - unanswerable_empty,
            "abstention_required_query_count": len(abstention_required),
            "correct_abstention_count": correctly_abstained,
            "abstention_false_positive_count": abstention_false_positive,
            "abstention_rate": _round(correctly_abstained / len(abstention_required))
            if abstention_required else None,
            "false_positive_query_rate": _round(abstention_false_positive / len(abstention_required))
            if abstention_required else None,
            "clarification_required_query_count": len(clarification_required),
            "clarification_queries_with_retrieval_count": clarification_with_results,
            "status": "MEASURED" if unanswerable else "NOT_APPLICABLE",
        },
        "expected_behavior_counts": dict(sorted(Counter(
            query.get("expected_behavior", "UNKNOWN") for query in queries
        ).items())),
    }


def _group_breakdowns(
    queries: list[dict[str, Any]], corpus: list[dict[str, Any]], rows: list[dict[str, Any]],
) -> dict[str, Any]:
    rows_by_id = {row["query_id"]: row for row in rows}
    dimensions = {
        "by_language": "language",
        "by_project": "project_id",
        "by_category": "category",
        "by_difficulty": "difficulty",
        "by_answerability": "expected_answerability",
    }
    output: dict[str, Any] = {}
    for name, field in dimensions.items():
        groups: dict[str, list[dict[str, Any]]] = {}
        for query in queries:
            groups.setdefault(query[field], []).append(query)
        output[name] = {}
        for label in sorted(groups):
            selected = groups[label]
            selected_rows = [rows_by_id[query["query_id"]] for query in selected]
            scope_project = label if field == "project_id" else None
            metrics = calculate_group_metrics(selected, corpus, selected_rows, project_id=scope_project)
            output[name][label] = metrics
    return output


def _quality_assessment(
    contract: dict[str, Any], feasibility: dict[str, Any], aggregate: dict[str, Any], isolation: dict[str, Any],
) -> dict[str, Any]:
    criteria = contract.get("proposed_acceptance", {}).get("criteria")
    feasibility_by_id = {item["metric_id"]: item for item in feasibility.get("criteria", [])}
    if type(criteria) is not list or not criteria:
        _fail("metric_criteria_missing")
    metrics = aggregate["metrics"]
    results = []
    failed = []
    for criterion in criteria:
        metric_id = criterion["metric_id"]
        if metric_id == "cross_project_isolation_violations":
            actual = isolation["cross_project_leakage_count"]
        elif metric_id == "cross_split_isolation_violations":
            actual = isolation["cross_split_leakage_count"]
        elif metric_id in metrics:
            actual = metrics[metric_id].get("value")
        else:
            _fail("metric_criteria_unknown")
        feasible = feasibility_by_id.get(metric_id)
        if feasible is None or feasible.get("status") != "FEASIBLE":
            status, reason = "INVALID_TARGET", "METRIC_TARGET_NOT_FEASIBLE"
        elif actual is None:
            status, reason = "NOT_MEASURED", "METRIC_VALUE_UNAVAILABLE"
        elif criterion["operator"] == ">=" and actual >= criterion["threshold"]:
            status, reason = "MEETS_PROVISIONAL_TARGET", "DIAGNOSTIC_TARGET_MET"
        elif criterion["operator"] == "==" and actual == criterion["threshold"]:
            status, reason = "MEETS_PROVISIONAL_TARGET", "DIAGNOSTIC_TARGET_MET"
        else:
            status, reason = "BELOW_PROVISIONAL_TARGET", "MEASURED_VALUE_DOES_NOT_MEET_INACTIVE_THRESHOLD"
        row = {
            "metric_id": metric_id,
            "actual": actual,
            "operator": criterion["operator"],
            "threshold": criterion["threshold"],
            "theoretical_upper_bound": feasible.get("maximum_attainable") if feasible else None,
            "feasibility_status": feasible.get("status") if feasible else "UNKNOWN",
            "status": status,
            "reason": reason,
        }
        results.append(row)
        if status in {"BELOW_PROVISIONAL_TARGET", "INVALID_TARGET", "NOT_MEASURED"}:
            failed.append({"metric_id": metric_id, "reason": reason})
    if aggregate.get("invalid_result_evidence_count", 0):
        failed.append({"metric_id": "retrieval_result_evidence", "reason": "INVALID_RESULT_EVIDENCE_PRESENT"})
    if isolation["cross_project_leakage_count"] or isolation["cross_split_leakage_count"]:
        overall = "BLOCKED_ISOLATION_VIOLATION"
    elif aggregate.get("invalid_result_evidence_count", 0):
        overall = "BLOCKED_INVALID_RETRIEVAL_EVIDENCE"
    elif failed:
        overall = "BELOW_PROVISIONAL_TARGETS"
    else:
        overall = "MEETS_PROVISIONAL_TARGETS_NOT_APPROVED"
    return {
        "status": "DIAGNOSTIC_ONLY_NOT_APPROVED",
        "diagnostic_outcome": overall,
        "thresholds_active": False,
        "approval_status": "PENDING_HUMAN_REVIEW",
        "criteria": results,
        "failed_target_reasons": failed,
        "note": "These comparisons are diagnostic only; they do not accept the dataset or authorize runtime or production changes.",
    }


def evaluate_bundle(bundle: dict[str, Any], *, source_commit_sha: str = SOURCE_COMMIT_SHA) -> dict[str, Any]:
    manifest, corpus, queries = _validate_bundle(bundle)
    if source_commit_sha != SOURCE_COMMIT_SHA:
        _fail("source_commit_sha_unverified")
    dev_queries = [row for row in queries if row["split"] == DEVELOPMENT_SPLIT]
    dev_corpus = [row for row in corpus if row["split"] == DEVELOPMENT_SPLIT]
    dev_ids = {chunk["chunk_id"] for chunk in dev_corpus}
    dev_query_ids = {query["query_id"] for query in dev_queries}
    for query in dev_queries:
        if (query.get("project_id") not in PROJECT_SCOPES
                or query.get("expected_answerability") not in {"ANSWERABLE", "UNANSWERABLE"}
                or type(query.get("expected_relevant_chunk_ids")) is not list
                or any(item not in dev_ids for item in query["expected_relevant_chunk_ids"])):
            _fail("development_relevance_invalid")
        if any(next(chunk for chunk in dev_corpus if chunk["chunk_id"] == item)["project_id"] != query["project_id"]
               for item in query["expected_relevant_chunk_ids"]):
            _fail("development_relevance_scope_mismatch")

    retrieval_rows: list[dict[str, Any]] = []
    per_query: list[dict[str, Any]] = []
    metadata_by_original_id = {row["chunk_id"]: row for row in dev_corpus}
    citation_valid_count = 0
    returned_result_count = 0
    cross_project_leakage = 0
    cross_split_leakage = 0
    adapter_counts: dict[str, int] = {}

    # Build two disjoint indexes so out-of-project data cannot influence BM25
    # document frequencies, length normalization, ranking, or retrieval output.
    for project_id in sorted(PROJECT_SCOPES):
        project_queries = [query for query in dev_queries if query["project_id"] == project_id]
        project_chunks = [chunk for chunk in dev_corpus if chunk["project_id"] == project_id]
        if not project_queries or not project_chunks or len(project_chunks) > 100:
            _fail("project_development_scope_invalid")
        records, source_metadata = ki3._make_ki2_records(project_chunks, project_id, DEVELOPMENT_SPLIT)
        adapter_counts[project_id] = len(records)
        tenant_id, repository_id = PROJECT_SCOPES[project_id]
        try:
            index = build_index(records, tenant_id=tenant_id, repository_id=repository_id,
                                k1=ki3.DEFAULT_K1, b=ki3.DEFAULT_B, top_k=TOP_K)
        except ValueError:
            _fail("development_index_invalid")
        if index.statistics["document_count"] != len(project_chunks):
            _fail("development_index_count_mismatch")
        for query in project_queries:
            try:
                raw_results = index.search(query["query_text"], top_k=TOP_K)
            except ValueError as exc:
                code = getattr(exc, "code", "retrieval_failed")
                _fail(code if type(code) is str else "retrieval_failed")
            output_ids: list[str] = []
            query_invalid = 0
            for result in raw_results:
                returned_result_count += 1
                original = source_metadata.get(result.get("chunk_id")) if type(result) is dict else None
                if not index.validates_citation(result) or type(original) is not dict:
                    query_invalid += 1
                    continue
                citation_valid_count += 1
                original_id = original.get("chunk_id")
                if original_id not in metadata_by_original_id or original_id not in dev_ids:
                    _fail("retrieval_reference_out_of_development_scope")
                if original_id not in output_ids:
                    output_ids.append(original_id)
            try:
                scored = ki3.score_retrieval(output_ids, set(query["expected_relevant_chunk_ids"]))
            except ValueError as exc:
                _fail(getattr(exc, "code", "metric_input_invalid"))
            row = {
                "query_id": query["query_id"],
                "project_id": project_id,
                "split": DEVELOPMENT_SPLIT,
                "status": "COMPLETED" if query_invalid == 0 else "EVIDENCE_OR_ISOLATION_FAILURE",
                "retrieved_chunk_ids": output_ids,
            }
            retrieval_rows.append(row)
            relevant = set(query["expected_relevant_chunk_ids"])
            per_query.append({
                "query_id": query["query_id"],
                "language": query["language"],
                "project_id": project_id,
                "category": query["category"],
                "difficulty": query["difficulty"],
                "answerability": query["expected_answerability"],
                "expected_behavior": query["expected_behavior"],
                "status": row["status"],
                "retrieved_chunk_ids": output_ids,
                "relevant_hit_count": sum(item in relevant for item in output_ids),
                "result_count": len(output_ids),
                "invalid_result_evidence_count": query_invalid,
                "metrics": scored["metrics"],
            })
    if {row["query_id"] for row in retrieval_rows} != dev_query_ids:
        _fail("development_query_coverage_incomplete")
    # Independent scope checking over the actual returned IDs and the exact
    # development-only corpus supplied to the index.
    for row in retrieval_rows:
        query_project = row["project_id"]
        for chunk_id in row["retrieved_chunk_ids"]:
            metadata = metadata_by_original_id.get(chunk_id)
            if metadata is None or metadata["project_id"] != query_project:
                cross_project_leakage += 1
            if metadata is None or metadata["split"] != DEVELOPMENT_SPLIT:
                cross_split_leakage += 1

    aggregate = calculate_group_metrics(dev_queries, dev_corpus, retrieval_rows)
    breakdowns = _group_breakdowns(dev_queries, dev_corpus, retrieval_rows)
    isolation = {
        "cross_project_leakage_count": cross_project_leakage,
        "cross_split_leakage_count": cross_split_leakage,
        "project_indexes_are_separate": True,
        "runtime_tenant_isolation_proven": False,
    }
    metric_contract, _schema = dataset_validator.load_reference_metric_contract()
    feasibility = manifest["metric_contract"]["feasibility"]
    development_feasibility = {
        "overall": feasibility["development"],
        "by_project": {
            project: feasibility["by_project"][project][DEVELOPMENT_SPLIT]
            for project in sorted(PROJECT_SCOPES)
        },
    }
    acceptance = _quality_assessment(metric_contract, feasibility["development"], aggregate, isolation)
    abstention_miss_ids = sorted(
        row["query_id"] for row in per_query
        if row["answerability"] == "UNANSWERABLE"
        and row["expected_behavior"] in {"ABSTAIN_NO_EVIDENCE", "ABSTAIN_PROJECT_SCOPE"}
        and row["retrieved_chunk_ids"]
    )
    clarification_retrieval_ids = sorted(
        row["query_id"] for row in per_query
        if row["answerability"] == "UNANSWERABLE"
        and row["expected_behavior"] == "REQUEST_CLARIFICATION"
        and row["retrieved_chunk_ids"]
    )
    unavailable = {
        "faithfulness": "NOT_MEASURED_NO_GENERATION_PIPELINE",
        "answer_relevance": "NOT_MEASURED_NO_GENERATION_PIPELINE",
        "answer_citation_accuracy": "NOT_MEASURED_NO_GENERATED_ANSWERS",
        "normalized_precision_at_1": "NOT_DEFINED_BY_CONTRACT",
        "normalized_precision_at_3": "NOT_DEFINED_BY_CONTRACT",
        "normalized_precision_at_10": "NOT_DEFINED_BY_CONTRACT",
    }
    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "benchmark_id": "devobs-independent-rag-v2-development",
        "evaluation_status": (
            "BLOCKED_EVIDENCE_OR_ISOLATION_FAILURE"
            if cross_project_leakage or cross_split_leakage or aggregate["invalid_result_evidence_count"]
            else "COMPLETED_DIAGNOSTIC"
        ),
        "source_provenance": {
            "source_commit_sha": source_commit_sha,
            "source_commit_role": "VERIFIED_BASE_FOR_V2_DATASET_AND_KI3_ENGINE",
            "dataset_revision": manifest["dataset_revision"],
            "evaluator_version": "devobs-independent-rag-v2-evaluator-v1",
            "evaluator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        },
        "dataset": {
            "dataset_id": manifest["dataset_id"],
            "dataset_sha256": bundle["dataset_sha256"],
            "partition": DEVELOPMENT_SPLIT,
            "evaluated_query_count": len(dev_queries),
            "evaluated_corpus_chunk_count": len(dev_corpus),
            "v1_fingerprints": bundle.get("v1_fingerprints", {
                "dataset_sha256": EXPECTED_V1_DATASET_SHA256,
                "historical_report_sha256": EXPECTED_V1_REPORT_SHA256,
            }),
        },
        "metric_contract": {
            "version": metric_contract["contract_version"],
            "sha256": bundle.get("metric_contract_sha256"),
            "approval_status": metric_contract["approval_status"],
            "active": metric_contract["proposed_acceptance"]["active"],
            "thresholds_are_provisional": True,
        },
        "environment": {
            "python_version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "platform": platform.system(),
            "architecture": platform.machine(),
        },
        "retrieval_configuration": {
            "engine_id": ki3.RETRIEVAL_ENGINE_ID,
            "engine_version": ki3.RETRIEVAL_ENGINE_VERSION,
            "algorithm": "BM25",
            "k1": ki3.DEFAULT_K1,
            "b": ki3.DEFAULT_B,
            "top_k": TOP_K,
            "k_values": list(K_VALUES),
            "scope": "TWO_SEPARATE_PROJECT_SCOPED_DEVELOPMENT_INDEXES",
            "per_project_index_chunk_counts": adapter_counts,
        },
        "evaluation_scope": {
            "split": DEVELOPMENT_SPLIT,
            "sealed_partition_executed": False,
            "sealed_records_used_for_retrieval": False,
            "sealed_split_tuning_performed": False,
            "query_text_and_source_text_included": False,
        },
        "metric_denominators": {
            "precision_at_k": "ALL_DEVELOPMENT_QUERIES; FIXED_K_SLOTS; UNANSWERABLE_QUERIES_RETAINED_WITH_ZERO_RELEVANT_HITS",
            "recall_hit_rate_mrr_ndcg": "ANSWERABLE_DEVELOPMENT_QUERIES_WITH_VALID_RELEVANCE_LABELS_ONLY",
            "normalized_precision_at_5": "CONTRACT_MACRO_FIXED_K_HITS_DIVIDED_BY_ORACLE_MACRO_FIXED_K_HITS; NULL_IF_ZERO_ORACLE",
            "retrieval_coverage": "ALL_DEVELOPMENT_QUERIES",
            "unanswerable_behavior": "UNANSWERABLE_DEVELOPMENT_QUERIES",
        },
        "aggregate": aggregate,
        "breakdowns": breakdowns,
        "per_query_results": sorted(per_query, key=lambda row: row["query_id"]),
        "retrieval_reference_validation": {
            "valid_reference_count": citation_valid_count,
            "returned_result_count": returned_result_count,
            "accuracy": _round(citation_valid_count / returned_result_count) if returned_result_count else None,
            "status": "MEASURED" if returned_result_count else "NOT_APPLICABLE",
        },
        "isolation": isolation,
        "metric_feasibility_bounds": development_feasibility,
        "acceptance_assessment": acceptance,
        "diagnostic_findings": [
            {
                "finding_id": "BM25_DOES_NOT_IMPLEMENT_ABSTENTION",
                "observed_abstention_required_queries": aggregate["unanswerable_behavior"][
                    "abstention_required_query_count"
                ],
                "retrieved_candidates_for_abstention_required_queries": aggregate["unanswerable_behavior"][
                    "abstention_false_positive_count"
                ],
                "affected_query_ids": abstention_miss_ids,
                "clarification_queries_with_candidates": clarification_retrieval_ids,
                "reason": "The lexical engine returns candidate chunks and has no answerability or abstention decision stage.",
                "effect": "Do not interpret high answerable-query ranking scores as safe behavior on unanswerable prompts.",
            }
        ] if aggregate["unanswerable_behavior"]["abstention_false_positive_count"] else [],
        "unavailable_metrics": unavailable,
        "reproducibility": {
            "deterministic_serialization": "UTF-8 canonical JSON; sorted keys; compact separators",
            "timing_fields_in_deterministic_report": False,
            "input_fingerprint_verified_before_evaluation": True,
            "historical_v1_fingerprints_verified_as_bytes": True,
            "report_fingerprint_method": "SHA-256 of canonical report excluding report_sha256",
        },
        "limitations": [
            "The corpus and project labels are synthetic; CineForge-AI rows do not verify its runtime architecture or capabilities.",
            "Project-specific indexes prove only this benchmark's synthetic filtering, not authenticated runtime tenant isolation.",
            "The metric contract is PENDING_HUMAN_REVIEW and inactive; diagnostic target comparisons do not authorize acceptance or deployment.",
            "No answer generation is implemented, so generation-dependent metrics are not measured.",
            "The lexical engine has no abstention classifier; a retrieved candidate on an unanswerable query is recorded and not suppressed.",
            "No latency or resource timing is included because volatile timing is intentionally excluded from deterministic benchmark output.",
        ],
    }
    report["report_sha256"] = hashlib.sha256(_canonical_json(report)).hexdigest()
    return report


def evaluate_dataset(*, source_commit_sha: str = SOURCE_COMMIT_SHA) -> dict[str, Any]:
    return evaluate_bundle(load_dataset_bundle(), source_commit_sha=source_commit_sha)


def serialize_report(report: dict[str, Any]) -> bytes:
    if type(report) is not dict or type(report.get("report_sha256")) is not str:
        _fail("report_invalid")
    payload = dict(report)
    expected = payload.pop("report_sha256")
    if hashlib.sha256(_canonical_json(payload)).hexdigest() != expected:
        _fail("report_fingerprint_mismatch")
    return _canonical_json(report) + b"\n"


def write_report(report: dict[str, Any], *, overwrite: bool = False) -> Path:
    if type(overwrite) is not bool:
        _fail("overwrite_option_invalid")
    destination = REPORT_PATH
    if (destination != DATASET_DIR / "reports" / "development-baseline.json"
            or destination.is_symlink()
            or (DATASET_DIR / "reports").is_symlink()):
        _fail("report_destination_invalid")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.parent.is_dir():
        _fail("report_destination_invalid")
    if destination.exists() and not overwrite:
        _fail("report_exists")
    payload = serialize_report(report)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, prefix=".development-baseline-",
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
        if overwrite:
            temporary.replace(destination)
        else:
            try:
                os.link(temporary, destination)
            except FileExistsError:
                _fail("report_exists")
            temporary.unlink()
    except BenchmarkError:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise
    except OSError:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        _fail("report_write_failed")
    return destination


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-report", action="store_true", help="write the fixed V2 development report path")
    parser.add_argument("--overwrite", action="store_true", help="explicitly replace an existing report")
    args = parser.parse_args(argv)
    if args.overwrite and not args.write_report:
        parser.error("--overwrite requires --write-report")
    try:
        report = evaluate_dataset()
        if args.write_report:
            path = write_report(report, overwrite=args.overwrite)
            print(json.dumps({"status": "PASS", "report_path": path.relative_to(ROOT).as_posix(),
                              "report_sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
                             sort_keys=True, separators=(",", ":")))
        else:
            sys.stdout.buffer.write(serialize_report(report))
        return 0
    except BenchmarkError as exc:
        print(json.dumps({"status": "FAIL", "error": exc.code}, sort_keys=True, separators=(",", ":")),
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
