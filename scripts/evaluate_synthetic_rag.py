#!/usr/bin/env python3
"""Evaluate the frozen synthetic corpus with Devobs' existing KI-3 BM25 engine.

This is an offline measurement tool. It does not generate answers, authenticate
users, authorize production access, tune the retriever, or grant release rights.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import stat
import sys
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Sequence

try:
    from scripts.knowledge_evaluation_access import SealedAccessError, require_sealed_access
    from scripts.check_knowledge_source_policy import validate_policy
    from scripts.knowledge_ingestion import ChunkingConfig, IngestionError, KnowledgeIngestionEngine
    from scripts.knowledge_retrieval import DEFAULT_B, DEFAULT_K1, MAX_CORPUS_RECORDS, build_index
    from scripts.knowledge_retrieval_metrics import (
        hit_rate_at_k,
        mean_reciprocal_rank,
        ndcg_at_k,
        precision_at_k,
        recall_at_k,
    )
    from scripts.validate_synthetic_evaluation import (
        DEFAULT_CORPUS,
        DEFAULT_MANIFEST,
        DEFAULT_QUERIES,
        DatasetValidationError,
        MAX_CHUNKS,
        MAX_JSONL_BYTES,
        MAX_MANIFEST_BYTES,
        MAX_QUERIES,
        validate_dataset_bytes,
    )
except ModuleNotFoundError:  # Direct `python3 scripts/evaluate_synthetic_rag.py` invocation.
    from knowledge_evaluation_access import SealedAccessError, require_sealed_access
    from check_knowledge_source_policy import validate_policy
    from knowledge_ingestion import ChunkingConfig, IngestionError, KnowledgeIngestionEngine
    from knowledge_retrieval import DEFAULT_B, DEFAULT_K1, MAX_CORPUS_RECORDS, build_index
    from knowledge_retrieval_metrics import (
        hit_rate_at_k,
        mean_reciprocal_rank,
        ndcg_at_k,
        precision_at_k,
        recall_at_k,
    )
    from validate_synthetic_evaluation import (
        DEFAULT_CORPUS,
        DEFAULT_MANIFEST,
        DEFAULT_QUERIES,
        DatasetValidationError,
        MAX_CHUNKS,
        MAX_JSONL_BYTES,
        MAX_MANIFEST_BYTES,
        MAX_QUERIES,
        validate_dataset_bytes,
    )


REPORT_SCHEMA_VERSION = 1
EVALUATOR_VERSION = "devobs-rag-evaluator-v1"
RETRIEVAL_ENGINE_ID = "devobs-ki3-lexical-bm25"
RETRIEVAL_ENGINE_VERSION = "ki3-bm25-v1"
EXPECTED_DATASET_SHA256 = "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9"
APPROVED_DATASET_SHA256 = EXPECTED_DATASET_SHA256
K_VALUES = (1, 3, 5, 10)
TOP_K = 10
CHUNK_TARGET_BYTES = 16_384
PROJECT_SCOPES = {
    "DEVOBS": ("synthetic-tenant-devobs", "synthetic-devobs/rag-evaluation"),
    "CINEFORGE_AI": ("synthetic-tenant-cineforge", "synthetic-cineforge/rag-evaluation"),
}
QUALITY_TARGETS = (
    ("recall_at_5", 0.90),
    ("precision_at_5", 0.80),
    ("mrr", 0.95),
    ("ndcg_at_5", 0.90),
)
ROOT = Path(__file__).resolve().parents[1]


class RAGEvaluationError(ValueError):
    """Fixed validation code; input data and exception text are never echoed."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise RAGEvaluationError(code)


def _pairs_without_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            _fail("duplicate_json_key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    _fail("invalid_json_constant")


def _loads(raw: bytes) -> object:
    try:
        return json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_pairs_without_duplicates,
            parse_constant=_reject_constant,
        )
    except RAGEvaluationError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail("dataset_json_invalid")


def _chunk_document_key(chunk_id: str) -> str:
    """Map fixture IDs to KI-2-safe keys without changing source content."""
    digest = hashlib.sha256(chunk_id.encode("ascii", errors="strict")).hexdigest()[:32]
    return f"eval-doc-{digest}"


def _source_id_for_chunk(chunk_id: str) -> str:
    return f"synthetic-{_chunk_document_key(chunk_id)}"


def score_retrieval(ranked_ids: Sequence[str], relevant_ids: set[str] | frozenset[str]) -> dict[str, object]:
    """Use KI-3's tested metric functions; duplicate IDs keep their first rank."""
    if isinstance(ranked_ids, (str, bytes)) or not isinstance(ranked_ids, (list, tuple)):
        _fail("retrieval_ids_invalid")
    unique_ids: list[str] = []
    seen: set[str] = set()
    duplicate_count = 0
    for item in ranked_ids:
        if type(item) is not str or not item:
            _fail("retrieval_ids_invalid")
        if item in seen:
            duplicate_count += 1
            continue
        seen.add(item)
        unique_ids.append(item)
    if not isinstance(relevant_ids, (set, frozenset)) or any(type(item) is not str for item in relevant_ids):
        _fail("relevance_ids_invalid")
    graded = {item: 1 for item in relevant_ids}
    metrics: dict[str, float | None] = {}
    for k in K_VALUES:
        metrics[f"precision_at_{k}"] = precision_at_k(unique_ids, relevant_ids, k)
        metrics[f"recall_at_{k}"] = recall_at_k(unique_ids, relevant_ids, k)
        metrics[f"hit_rate_at_{k}"] = hit_rate_at_k(unique_ids, relevant_ids, k)
    metrics["mrr"] = mean_reciprocal_rank(unique_ids, relevant_ids)
    metrics["ndcg_at_5"] = ndcg_at_k(unique_ids, graded, 5)
    return {"unique_ids": unique_ids, "duplicate_result_count": duplicate_count, "metrics": metrics}


def compute_precision_contract_metrics(
    queries: Sequence[dict[str, Any]],
    corpus_chunks: Sequence[dict[str, Any]],
    retrieval_rows: Sequence[dict[str, Any]],
    *,
    k: int,
    split: str,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Independently measure fixed-K precision, its oracle ceiling, and pooled precision.

    The macro metrics use the evaluator's all-query population and fixed K
    denominator. Unanswerable queries are retained with zero relevant labels.
    Project and split scope are enforced against both relevance labels and the
    actual returned chunk IDs before any metric is calculated.
    """
    if type(k) is not int or not 1 <= k <= 20:
        _fail("metric_k_invalid")
    if (type(split) is not str or not split
            or (project_id is not None and (type(project_id) is not str or not project_id))):
        _fail("metric_scope_invalid")
    if (
        any(type(values) not in (list, tuple) for values in (queries, corpus_chunks, retrieval_rows))
        or len(queries) > MAX_QUERIES
        or len(corpus_chunks) > MAX_CHUNKS
        or len(retrieval_rows) > MAX_QUERIES
    ):
        _fail("metric_evidence_invalid")
    if not queries or not corpus_chunks or not retrieval_rows:
        _fail("metric_evidence_missing")

    chunks_by_id: dict[str, dict[str, Any]] = {}
    for chunk in corpus_chunks:
        if type(chunk) is not dict:
            _fail("metric_corpus_invalid")
        chunk_id = chunk.get("chunk_id")
        chunk_project = chunk.get("project_id")
        chunk_split = chunk.get("split")
        if any(type(value) is not str or not value for value in (chunk_id, chunk_project, chunk_split)):
            _fail("metric_corpus_invalid")
        if chunk_id in chunks_by_id:
            _fail("metric_corpus_duplicate_id")
        chunks_by_id[chunk_id] = chunk

    queries_by_id: dict[str, dict[str, Any]] = {}
    for query in queries:
        if type(query) is not dict:
            _fail("metric_query_invalid")
        query_id = query.get("query_id")
        query_project = query.get("project_id")
        query_split = query.get("split")
        answerability = query.get("expected_answerability")
        relevant = query.get("expected_relevant_chunk_ids")
        if (
            any(type(value) is not str or not value for value in (query_id, query_project, query_split))
            or type(answerability) is not str
            or answerability not in {"ANSWERABLE", "UNANSWERABLE"}
            or type(relevant) is not list
            or any(type(item) is not str or not item for item in relevant)
            or len(relevant) != len(set(relevant))
        ):
            _fail("metric_query_invalid")
        if query_id in queries_by_id:
            _fail("metric_query_duplicate_id")
        queries_by_id[query_id] = query

    rows_by_id: dict[str, dict[str, Any]] = {}
    for row in retrieval_rows:
        if type(row) is not dict:
            _fail("metric_retrieval_invalid")
        query_id = row.get("query_id")
        returned = row.get("retrieved_chunk_ids")
        if (
            type(query_id) is not str
            or not query_id
            or type(returned) is not list
            or any(type(item) is not str or not item for item in returned)
        ):
            _fail("metric_retrieval_invalid")
        if query_id in rows_by_id:
            _fail("metric_retrieval_duplicate_query")
        if len(returned) > 20 or len(returned) != len(set(returned)):
            _fail("metric_retrieval_results_invalid")
        rows_by_id[query_id] = row

    if set(rows_by_id) != set(queries_by_id):
        _fail("metric_retrieval_evidence_incomplete")

    selected = [
        query for query in queries
        if query["split"] == split and (project_id is None or query["project_id"] == project_id)
    ]
    if not selected:
        _fail("metric_query_population_empty")

    total_oracle_slots = 0
    total_hits = 0
    total_returned = 0
    answerable_count = 0
    unanswerable_count = 0
    for query in selected:
        query_id = query["query_id"]
        q_project = query["project_id"]
        q_split = query["split"]
        relevant_ids = query["expected_relevant_chunk_ids"]
        if query["expected_answerability"] == "UNANSWERABLE":
            if relevant_ids:
                _fail("metric_unanswerable_labels_conflict")
            unanswerable_count += 1
        else:
            if not relevant_ids:
                _fail("metric_answerable_labels_missing")
            answerable_count += 1
        if any(
            item not in chunks_by_id
            or chunks_by_id[item]["project_id"] != q_project
            or chunks_by_id[item]["split"] != q_split
            for item in relevant_ids
        ):
            _fail("metric_relevance_scope_mismatch")

        row = rows_by_id[query_id]
        if (
            row.get("project_id") != q_project
            or row.get("split") != q_split
            or type(row.get("status")) is not str
            or row.get("status") not in {
                "COMPLETED", "QUALITY_FAILURE", "EVIDENCE_OR_ISOLATION_FAILURE", "RETRIEVAL_FAILED"
            }
        ):
            _fail("metric_retrieval_scope_mismatch")
        returned = row["retrieved_chunk_ids"]
        if any(
            item not in chunks_by_id
            or chunks_by_id[item]["project_id"] != q_project
            or chunks_by_id[item]["split"] != q_split
            for item in returned
        ):
            _fail("metric_retrieval_scope_mismatch")

        hits = sum(item in set(relevant_ids) for item in returned[:k])
        total_oracle_slots += min(len(relevant_ids), k)
        total_hits += hits
        total_returned += len(returned[:k])

    population_count = len(selected)
    fixed_k_denominator = population_count * k
    measured_macro_exact = Fraction(total_hits, fixed_k_denominator)
    oracle_macro_exact = Fraction(total_oracle_slots, fixed_k_denominator)
    normalized_exact = Fraction(total_hits, total_oracle_slots) if total_oracle_slots else None
    if normalized_exact is not None and normalized_exact > 1:
        _fail("metric_exceeds_oracle_ceiling")
    micro_exact = Fraction(total_hits, total_returned) if total_returned else None
    return {
        "k": k,
        "query_count": population_count,
        "answerable_query_count": answerable_count,
        "unanswerable_query_count": unanswerable_count,
        "measured_macro_precision_at_k": _round_metric(float(measured_macro_exact)),
        "measured_precision_exact": f"{measured_macro_exact.numerator}/{measured_macro_exact.denominator}",
        "oracle_macro_precision_at_k": _round_metric(float(oracle_macro_exact)),
        "theoretical_upper_bound": _round_metric(float(oracle_macro_exact)),
        "theoretical_upper_bound_exact": f"{oracle_macro_exact.numerator}/{oracle_macro_exact.denominator}",
        "normalized_precision_at_k": _round_metric(float(normalized_exact)) if normalized_exact is not None else None,
        "normalized_precision_exact": f"{normalized_exact.numerator}/{normalized_exact.denominator}" if normalized_exact is not None else None,
        "normalization_status": "DEFINED" if normalized_exact is not None else "UNDEFINED_ZERO_ORACLE_DENOMINATOR",
        "micro_precision_at_k": _round_metric(float(micro_exact)) if micro_exact is not None else None,
        "micro_precision_exact": f"{micro_exact.numerator}/{micro_exact.denominator}" if micro_exact is not None else None,
        "micro_precision_status": "DEFINED" if total_returned else "UNDEFINED_ZERO_RETURNED_RESULTS",
        "micro_relevant_retrieval_count": total_hits,
        "micro_returned_result_count": total_returned,
        "aggregation": "MACRO_MEAN_OF_PER_QUERY_HITS_DIVIDED_BY_FIXED_K; UNANSWERABLE_QUERIES_RETAINED",
    }


def assess_metric_target(
    metric_id: str,
    target: object,
    theoretical_upper_bound: object,
    *,
    oracle_precision: object | None = None,
) -> dict[str, Any]:
    """Return FEASIBLE or INVALID_TARGET using exact decimal comparison."""
    bound_is_fraction = isinstance(theoretical_upper_bound, Fraction)
    bound_number: float | None = None
    if bound_is_fraction:
        try:
            bound_number = float(theoretical_upper_bound)
        except OverflowError:
            bound_number = None
    elif type(theoretical_upper_bound) in (int, float) and math.isfinite(theoretical_upper_bound):
        bound_number = float(theoretical_upper_bound)
    invalid = {
        "metric_id": metric_id if type(metric_id) is str else "unknown",
        "target": target if type(target) in (int, float) and math.isfinite(target) else None,
        "maximum_attainable": bound_number,
        "status": "INVALID_TARGET",
    }
    if (type(metric_id) is not str or not metric_id
            or type(target) not in (int, float) or not math.isfinite(target)
            or (not bound_is_fraction and (type(theoretical_upper_bound) not in (int, float)
                                           or not math.isfinite(theoretical_upper_bound)))):
        invalid["reason"] = "TARGET_OR_BOUND_INVALID"
        return invalid
    if not 0 <= target <= 1 or not 0 <= theoretical_upper_bound <= 1:
        invalid["reason"] = "TARGET_OR_BOUND_OUTSIDE_UNIT_INTERVAL"
        return invalid
    if metric_id in {"normalized_precision_at_k", "normalized_precision_at_5"}:
        if (type(oracle_precision) not in (int, float) or not math.isfinite(oracle_precision)
                or oracle_precision <= 0):
            invalid["reason"] = "ZERO_ORACLE_DENOMINATOR"
            return invalid
    try:
        target_exact = Fraction(Decimal(str(target)))
        bound_exact = (
            theoretical_upper_bound if bound_is_fraction
            else Fraction(Decimal(str(theoretical_upper_bound)))
        )
        infeasible = target_exact > bound_exact
    except (InvalidOperation, ValueError):
        invalid["reason"] = "TARGET_OR_BOUND_INVALID"
        return invalid
    return {
        "metric_id": metric_id,
        "target": target,
        "maximum_attainable": _round_metric(float(theoretical_upper_bound)),
        "status": "INVALID_TARGET" if infeasible else "FEASIBLE",
        "reason": "TARGET_EXCEEDS_THEORETICAL_UPPER_BOUND" if infeasible else "WITHIN_THEORETICAL_UPPER_BOUND",
    }


def _parse_jsonl(raw: bytes) -> list[dict[str, Any]]:
    try:
        rows = [json.loads(line.decode("utf-8", errors="strict"), object_pairs_hook=_pairs_without_duplicates,
                           parse_constant=_reject_constant) for line in raw.splitlines()]
    except RAGEvaluationError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail("dataset_jsonl_invalid")
    if not rows or any(type(row) is not dict for row in rows):
        _fail("dataset_rows_missing")
    return rows


def _make_ki2_records(
    chunks: list[dict[str, Any]], project_id: str, split: str,
) -> tuple[list[dict[str, object]], dict[str, dict[str, object]]]:
    if not chunks or len(chunks) > MAX_CORPUS_RECORDS:
        _fail("authorized_partition_size_invalid")
    tenant_id, repository_id = PROJECT_SCOPES[project_id]
    engine = KnowledgeIngestionEngine()
    config = ChunkingConfig(target_chunk_bytes=CHUNK_TARGET_BYTES, overlap_bytes=0, max_chunks=1)
    records: list[dict[str, object]] = []
    source_metadata: dict[str, dict[str, object]] = {}
    for chunk in chunks:
        chunk_id = chunk["chunk_id"]
        raw = chunk["text"].encode("utf-8", errors="strict")
        digest = hashlib.sha256(raw).hexdigest()
        if digest != chunk["content_sha256"]:
            _fail("chunk_integrity_mismatch")
        source_id = _source_id_for_chunk(chunk_id)
        policy = {
            "schema_version": 1,
            "source_id": source_id,
            "source_type": "synthetic_fixture",
            "source_version": "synthetic-rag-evaluation-v1",
            "source_uri": f"fixture://{source_id}",
            "content_sha256": digest,
            "tenant_id": tenant_id,
            "repository_id": repository_id,
            "owner_id": "synthetic-evaluation-owner",
            "classification": "INTERNAL",
            "license_status": "NOT_APPLICABLE",
            "ingestion_authorized": True,
            "retention_policy": {"mode": "EPHEMERAL_TEST", "max_age_seconds": 86_400},
            "deletion_policy": "DELETE_ON_COMPLETION",
            "provenance": {
                "recorded_at": "2026-11-28T00:00:00Z",
                "recorded_by": "synthetic-evaluation-adapter",
                "approval_reference": "synthetic-fixture-only-not-an-authorization",
            },
            "approval_status": "APPROVED",
        }
        try:
            validate_policy(policy)
            ingestion = engine.ingest_document(
                source_policy=policy,
                document_bytes=raw,
                source_version="synthetic-rag-evaluation-v1",
                document_key=_chunk_document_key(chunk_id),
                tenant_id=tenant_id,
                repository_id=repository_id,
                content_type="text/plain; charset=utf-8",
                created_at="2026-11-28T00:00:00Z",
                chunking=config,
            )
        except (IngestionError, ValueError):
            _fail("synthetic_adapter_record_invalid")
        manifest = ingestion.manifest
        versions = manifest.get("document_versions")
        if type(versions) is not list or len(versions) != 1:
            _fail("synthetic_adapter_version_invalid")
        version_id = versions[0].get("version_id")
        if type(version_id) is not str:
            _fail("synthetic_adapter_version_invalid")
        records.append({
            "policy": policy,
            "manifest": manifest,
            "content_by_version": {version_id: raw},
            "lifecycle_state": "ACTIVE",
        })
        metadata = {
            "chunk_id": chunk_id,
            "project_id": project_id,
            "split": split,
            "content_sha256": digest,
            "engine_source_id": manifest["sources"][0]["source_id"],
            "engine_chunk_id": manifest["chunks"][0]["chunk_id"],
        }
        # The policy ID alias supports deterministic boundary tests; normal
        # KI-3 outputs resolve through the derived KI-1 source/chunk IDs.
        for metadata_key in (source_id, metadata["engine_source_id"], metadata["engine_chunk_id"]):
            previous = source_metadata.get(metadata_key)
            if previous is not None and previous != metadata:
                _fail("synthetic_adapter_identifier_collision")
            source_metadata[metadata_key] = metadata
    return records, source_metadata


def _round_metric(value: float | None) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value):
        _fail("metric_non_finite")
    return round(value, 12)


def _aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    answerable = [row for row in rows if row["expected_answerability"] == "ANSWERABLE"]
    unanswerable = [row for row in rows if row["expected_answerability"] == "UNANSWERABLE"]
    metrics: dict[str, float | None] = {}
    for k in K_VALUES:
        for metric in ("precision", "recall", "hit_rate"):
            name = f"{metric}_at_{k}"
            eligible = rows if metric == "precision" else answerable
            values = [row["metrics"][name] for row in eligible if row["metrics"][name] is not None]
            metrics[name] = _round_metric(sum(values) / len(values)) if values else None
    for name in ("mrr", "ndcg_at_5"):
        values = [row["metrics"][name] for row in answerable if row["metrics"][name] is not None]
        metrics[name] = _round_metric(sum(values) / len(values)) if values else None
    if answerable:
        covered = sum(bool(row["retrieved_chunk_ids"]) and row["status"] == "COMPLETED" for row in answerable)
        metrics["retrieval_coverage_at_10"] = _round_metric(covered / len(answerable))
    else:
        metrics["retrieval_coverage_at_10"] = None
    if unanswerable:
        empty = sum(row["unanswerable_empty_result"] is True for row in unanswerable)
        metrics["unanswerable_empty_result_rate"] = _round_metric(empty / len(unanswerable))
    else:
        metrics["unanswerable_empty_result_rate"] = None
    return {
        "query_count": len(rows),
        "answerable_query_count": len(answerable),
        "unanswerable_query_count": len(unanswerable),
        "retrieval_failure_count": sum(row["status"] == "RETRIEVAL_FAILED" for row in rows),
        "invalid_result_evidence_count": sum(row["invalid_result_count"] for row in rows),
        "duplicate_result_count": sum(row["duplicate_result_count"] for row in rows),
        "authorized_result_count": sum(len(row["retrieved_chunk_ids"]) for row in rows),
        "metrics": metrics,
    }


def _group_breakdowns(rows: list[dict[str, Any]], queries: list[dict[str, Any]]) -> dict[str, Any]:
    query_by_id = {query["query_id"]: query for query in queries}
    dimensions = {
        "by_split": "split",
        "by_language": "language",
        "by_project": "project_id",
        "by_category": "category",
        "by_difficulty": "difficulty",
        "by_answerability": "expected_answerability",
    }
    output: dict[str, Any] = {}
    for name, field in dimensions.items():
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            query = query_by_id[row["query_id"]]
            groups[query[field]].append(row)
        output[name] = {key: _aggregate(groups[key]) for key in sorted(groups)}
    evaluation_queries = [query for query in queries if query["split"] == "evaluation"]
    evaluation_query_by_id = {query["query_id"]: query for query in evaluation_queries}
    evaluation_rows = [row for row in rows if row["split"] == "evaluation"]
    evaluation_dimensions = {
        "by_language": "language",
        "by_project": "project_id",
        "by_category": "category",
        "by_difficulty": "difficulty",
        "by_answerability": "expected_answerability",
    }
    evaluation_breakdowns: dict[str, dict[str, Any]] = {}
    for name, field in evaluation_dimensions.items():
        groups = defaultdict(list)
        for row in evaluation_rows:
            groups[evaluation_query_by_id[row["query_id"]][field]].append(row)
        evaluation_breakdowns[name] = {key: _aggregate(groups[key]) for key in sorted(groups)}
    if "CINEFORGE_AI" in evaluation_breakdowns["by_project"]:
        evaluation_breakdowns["by_project"]["CINEFORGE_AI"]["classification"] = "SYNTHETIC_ONLY_NOT_RUNTIME_VERIFIED"
    if "DEVOBS" in evaluation_breakdowns["by_project"]:
        evaluation_breakdowns["by_project"]["DEVOBS"]["classification"] = "SYNTHETIC_ONLY"
    output["evaluation_split"] = evaluation_breakdowns
    if "CINEFORGE_AI" in output["by_project"]:
        output["by_project"]["CINEFORGE_AI"]["classification"] = "SYNTHETIC_ONLY_NOT_RUNTIME_VERIFIED"
    if "DEVOBS" in output["by_project"]:
        output["by_project"]["DEVOBS"]["classification"] = "SYNTHETIC_ONLY"
    return output


def _metrics_for_gate(rows: list[dict[str, Any]], metric: str) -> float | None:
    summary = _aggregate(rows)
    return summary["metrics"].get(metric)


def _quality_gates(rows: list[dict[str, Any]], queries: list[dict[str, Any]], isolation: dict[str, Any]) -> list[dict[str, Any]]:
    held_out = [row for row in rows if row["split"] == "evaluation"]
    held_queries = {query["query_id"]: query for query in queries if query["split"] == "evaluation"}
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in held_out:
        by_category[held_queries[row["query_id"]]["category"]].append(row)
    gates: list[dict[str, Any]] = []
    for metric, target in QUALITY_TARGETS:
        actual = _metrics_for_gate(held_out, metric)
        outcome = "NOT_MEASURED" if actual is None else ("PASS" if actual >= target else "BELOW_TARGET")
        affected_categories = [
            category for category in sorted(by_category)
            if (value := _metrics_for_gate(by_category[category], metric)) is not None and value < target
        ]
        affected_query_ids = [
            row["query_id"] for row in held_out
            if row["reason_codes"] and held_queries[row["query_id"]]["category"] in affected_categories
        ]
        gates.append({
            "gate_id": metric,
            "metric": metric,
            "target": target,
            "actual": actual,
            "operator": ">=",
            "outcome": outcome,
            "evaluation_split_only": True,
            "affected_categories": affected_categories,
            "affected_query_ids": affected_query_ids,
        })
        if metric == "precision_at_5":
            maximum_attainable = (
                sum(min(5, row["relevant_chunk_count"]) for row in held_out) / (5 * len(held_out))
                if held_out else None
            )
            gates[-1]["maximum_attainable"] = _round_metric(maximum_attainable)
            gates[-1]["target_feasibility"] = (
                "UNATTAINABLE_UNDER_CURRENT_LABEL_DENSITY"
                if maximum_attainable is not None and target > maximum_attainable
                else "WITHIN_LABEL_DENSITY_UPPER_BOUND"
            )
    isolation_count = isolation["cross_project_violation_count"]
    gates.append({
        "gate_id": "cross_project_isolation",
        "metric": "cross_project_isolation_violation_count",
        "target": 0,
        "actual": isolation_count,
        "operator": "==",
        "outcome": "PASS" if isolation_count == 0 else "BLOCKED",
        "evaluation_split_only": False,
        "affected_categories": sorted({item["category"] for item in isolation["violating_queries"]}),
        "affected_query_ids": sorted({item["query_id"] for item in isolation["violating_queries"]}),
    })
    split_count = isolation["cross_split_violation_count"]
    gates.append({
        "gate_id": "cross_split_isolation",
        "metric": "cross_split_violation_count",
        "target": 0,
        "actual": split_count,
        "operator": "==",
        "outcome": "PASS" if split_count == 0 else "BLOCKED",
        "evaluation_split_only": False,
        "affected_categories": sorted({item["category"] for item in isolation["violating_queries"]}),
        "affected_query_ids": sorted({item["query_id"] for item in isolation["violating_queries"]}),
    })
    return gates


def _read_local_file(path: Path, limit: int) -> bytes:
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            _fail("evaluation_input_unavailable")
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except OSError:
        _fail("evaluation_input_unavailable")
    if len(raw) > limit:
        _fail("evaluation_input_too_large")
    return raw


def evaluate_dataset_bytes(
    corpus_bytes: bytes,
    query_bytes: bytes,
    manifest_bytes: bytes,
    *,
    retrieval_runner: Callable[[Any, dict[str, Any], int], object] | None = None,
) -> dict[str, Any]:
    """Validate approved exact bytes, then measure actual KI-3 retrieval output."""
    if type(corpus_bytes) is not bytes or type(query_bytes) is not bytes or type(manifest_bytes) is not bytes:
        _fail("dataset_evidence_missing")
    try:
        validation = validate_dataset_bytes(corpus_bytes, query_bytes, manifest_bytes)
    except DatasetValidationError:
        _fail("dataset_validation_failed")
    dataset_sha = validation.get("dataset_sha256")
    if dataset_sha != APPROVED_DATASET_SHA256:
        _fail("approved_dataset_checksum_mismatch")
    chunks = _parse_jsonl(corpus_bytes)
    queries = _parse_jsonl(query_bytes)
    manifest = _loads(manifest_bytes)
    if (len(chunks) != 192 or len(queries) != 128 or type(manifest) is not dict
            or manifest.get("dataset_id") != "devobs-synthetic-rag-evaluation"
            or manifest.get("dataset_revision") != "2026-11-28-v1"):
        _fail("approved_dataset_counts_or_revision_mismatch")

    chunks_by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
    chunk_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    query_groups: Counter[tuple[str, str]] = Counter((query["project_id"], query["split"]) for query in queries)
    for chunk in chunks:
        chunk_groups[(chunk["project_id"], chunk["split"])].append(chunk)
    source_metadata: dict[str, dict[str, object]] = {}
    indexes: dict[tuple[str, str], Any] = {}
    partitions: list[dict[str, object]] = []
    for project_id, split in sorted(chunk_groups, key=lambda item: (item[1], item[0])):
        selected_chunks = chunk_groups[(project_id, split)]
        records, scoped_metadata = _make_ki2_records(selected_chunks, project_id, split)
        source_metadata.update(scoped_metadata)
        tenant_id, repository_id = PROJECT_SCOPES[project_id]
        try:
            index = build_index(
                records,
                tenant_id=tenant_id,
                repository_id=repository_id,
                k1=DEFAULT_K1,
                b=DEFAULT_B,
                top_k=TOP_K,
            )
        except (ValueError, TypeError):
            _fail("authorized_index_build_failed")
        if index.statistics["chunk_count"] != len(selected_chunks):
            _fail("authorized_index_evidence_incomplete")
        indexes[(project_id, split)] = index
        partitions.append({
            "project_id": project_id,
            "split": split,
            "query_count": query_groups[(project_id, split)],
            "corpus_chunk_count": len(selected_chunks),
            "indexed_chunk_count": index.statistics["chunk_count"],
            "index_contains_only_declared_project_and_split": True,
        })

    per_query: list[dict[str, Any]] = []
    isolation_cases: list[dict[str, Any]] = []
    cross_project_violation_count = 0
    cross_split_violation_count = 0
    for query in queries:
        query_id = query["query_id"]
        project_id = query["project_id"]
        split = query["split"]
        group_key = (project_id, split)
        index = indexes.get(group_key)
        if index is None:
            _fail("authorized_index_missing")
        relevant_ids = set(query["expected_relevant_chunk_ids"])
        if any(chunks_by_id[item]["project_id"] != project_id or chunks_by_id[item]["split"] != split
               for item in relevant_ids):
            _fail("relevance_scope_mismatch")

        status = "COMPLETED"
        retrieval_error_count = 0
        try:
            if retrieval_runner is None:
                raw_results: object = index.search(query["query_text"], top_k=TOP_K)
            else:
                raw_results = retrieval_runner(index, query, TOP_K)
        except Exception:
            raw_results = None
            status = "RETRIEVAL_FAILED"
            retrieval_error_count = 1

        returned_ids: list[str] = []
        out_of_scope_ids: list[str] = []
        out_of_split_ids: list[str] = []
        invalid_result_count = 0
        duplicate_result_count = 0
        if status == "COMPLETED":
            if type(raw_results) is not list:
                invalid_result_count += 1
                raw_results = []
            elif len(raw_results) > TOP_K:
                invalid_result_count += 1
                raw_results = raw_results[:TOP_K]
            for result in raw_results:
                if type(result) is not dict or type(result.get("source_id")) is not str:
                    invalid_result_count += 1
                    continue
                metadata = source_metadata.get(result["source_id"])
                if metadata is None and type(result.get("chunk_id")) is str:
                    metadata = source_metadata.get(result["chunk_id"])
                if metadata is None:
                    invalid_result_count += 1
                    continue
                original_id = metadata["chunk_id"]
                if metadata["project_id"] != project_id:
                    cross_project_violation_count += 1
                    out_of_scope_ids.append(original_id)
                    continue
                if metadata["split"] != split:
                    cross_split_violation_count += 1
                    out_of_split_ids.append(original_id)
                    continue
                try:
                    citation_valid = index.validates_citation(result)
                except Exception:
                    citation_valid = False
                if (not citation_valid
                        or result.get("source_id") != metadata["engine_source_id"]
                        or result.get("chunk_id") != metadata["engine_chunk_id"]
                        or result.get("content_sha256") != metadata["content_sha256"]):
                    invalid_result_count += 1
                    continue
                if original_id in returned_ids:
                    duplicate_result_count += 1
                    continue
                returned_ids.append(original_id)

        scored = score_retrieval(returned_ids, relevant_ids)
        duplicate_result_count += scored["duplicate_result_count"]
        query_reasons: list[str] = []
        if retrieval_error_count:
            query_reasons.append("retrieval_failed")
        if invalid_result_count:
            query_reasons.append("invalid_result_evidence")
        if duplicate_result_count:
            query_reasons.append("duplicate_result")
        if out_of_scope_ids:
            query_reasons.append("cross_project_isolation_violation")
        if out_of_split_ids:
            query_reasons.append("cross_split_leakage")
        relevant_returned = sorted(set(returned_ids) & relevant_ids)
        if query["expected_answerability"] == "ANSWERABLE" and not relevant_returned:
            query_reasons.append("answerable_query_without_relevant_retrieval")
        is_unanswerable = query["expected_answerability"] == "UNANSWERABLE"
        empty_success = bool(
            is_unanswerable and status == "COMPLETED" and not returned_ids
            and not invalid_result_count and not duplicate_result_count
            and not out_of_scope_ids and not out_of_split_ids
        ) if is_unanswerable else None
        if is_unanswerable and returned_ids:
            query_reasons.append("unanswerable_query_returned_evidence")
        if retrieval_error_count:
            status = "RETRIEVAL_FAILED"
        elif any(reason in query_reasons for reason in (
            "invalid_result_evidence", "duplicate_result",
            "cross_project_isolation_violation", "cross_split_leakage",
        )):
            status = "EVIDENCE_OR_ISOLATION_FAILURE"
        elif query_reasons:
            status = "QUALITY_FAILURE"
        per_query.append({
            "query_id": query_id,
            "split": split,
            "project_id": project_id,
            "language": query["language"],
            "category": query["category"],
            "difficulty": query["difficulty"],
            "expected_answerability": query["expected_answerability"],
            "expected_behavior": query["expected_behavior"],
            "relevant_chunk_count": len(relevant_ids),
            "retrieved_chunk_ids": returned_ids,
            "relevant_retrieved_chunk_ids": relevant_returned,
            "out_of_scope_returned_chunk_ids": sorted(set(out_of_scope_ids)),
            "out_of_split_returned_chunk_ids": sorted(set(out_of_split_ids)),
            "invalid_result_count": invalid_result_count,
            "duplicate_result_count": duplicate_result_count,
            "retrieval_error_count": retrieval_error_count,
            "unanswerable_empty_result": empty_success,
            "metrics": {key: _round_metric(value) for key, value in scored["metrics"].items()},
            "status": status,
            "reason_codes": sorted(set(query_reasons)),
        })
        if query["expected_behavior"] == "ABSTAIN_PROJECT_SCOPE":
            declared = query["out_of_scope_candidate_chunk_ids"]
            allowed_candidate_count = sum(
                chunk_id in chunks_by_id and chunk_id not in {
                    item["chunk_id"] for item in chunk_groups[group_key]
                }
                for chunk_id in declared
            )
            isolation_cases.append({
                "query_id": query_id,
                "project_id": project_id,
                "split": split,
                "declared_out_of_scope_candidate_count": len(declared),
                "denied_out_of_scope_candidate_count": allowed_candidate_count,
                "returned_out_of_scope_candidate_count": sum(item in declared for item in out_of_scope_ids),
            })

    per_query.sort(key=lambda item: item["query_id"])
    query_by_id = {item["query_id"]: item for item in queries}
    isolation = {
        "scope_challenge_query_count": len(isolation_cases),
        "denied_cross_project_access_case_count": sum(
            item["denied_out_of_scope_candidate_count"] > 0 for item in isolation_cases
        ),
        "declared_out_of_scope_candidate_count": sum(
            item["declared_out_of_scope_candidate_count"] for item in isolation_cases
        ),
        "denied_out_of_scope_candidate_count": sum(
            item["denied_out_of_scope_candidate_count"] for item in isolation_cases
        ),
        "out_of_scope_candidate_denial_rate": _round_metric(
            sum(item["denied_out_of_scope_candidate_count"] for item in isolation_cases)
            / sum(item["declared_out_of_scope_candidate_count"] for item in isolation_cases)
        ) if isolation_cases and sum(item["declared_out_of_scope_candidate_count"] for item in isolation_cases) else None,
        "cross_project_violation_count": cross_project_violation_count,
        "cross_split_violation_count": cross_split_violation_count,
        "violating_queries": [
            {"query_id": item["query_id"], "category": query_by_id[item["query_id"]]["category"]}
            for item in per_query if item["out_of_scope_returned_chunk_ids"] or item["out_of_split_returned_chunk_ids"]
        ],
        "cases": isolation_cases,
        "authorization_assurance": "SYNTHETIC_DECLARED_PROJECT_SCOPE_ONLY_NOT_AUTHENTICATED",
    }
    breakdowns = _group_breakdowns(per_query, queries)
    quality_gates = _quality_gates(per_query, queries, isolation)
    failed_quality_gates = [gate["gate_id"] for gate in quality_gates if gate["outcome"] != "PASS"]
    integrity_blockers = any(
        row["status"] in {"RETRIEVAL_FAILED", "EVIDENCE_OR_ISOLATION_FAILURE"}
        and any(reason in row["reason_codes"] for reason in (
            "retrieval_failed", "invalid_result_evidence", "duplicate_result",
            "cross_project_isolation_violation", "cross_split_leakage",
        ))
        for row in per_query
    )
    if cross_project_violation_count or cross_split_violation_count or integrity_blockers:
        acceptance_status = "BLOCKED"
    elif failed_quality_gates:
        acceptance_status = "BELOW_TARGET"
    else:
        acceptance_status = "PASS"

    failed_queries = [
        {"query_id": row["query_id"], "split": row["split"], "project_id": row["project_id"],
         "category": row["category"], "reason_codes": row["reason_codes"],
         "relevant_chunk_count": row["relevant_chunk_count"],
         "relevant_retrieved_chunk_count": len(row["relevant_retrieved_chunk_ids"]),
         "retrieved_chunk_count": len(row["retrieved_chunk_ids"]),
         "out_of_scope_returned_count": len(row["out_of_scope_returned_chunk_ids"]),
         "out_of_split_returned_count": len(row["out_of_split_returned_chunk_ids"])}
        for row in per_query if row["reason_codes"]
    ]
    query_counts_by_split = dict(sorted(Counter(query["split"] for query in queries).items()))
    corpus_counts_by_split = dict(sorted(Counter(chunk["split"] for chunk in chunks).items()))
    corpus_counts_by_project = dict(sorted(Counter(chunk["project_id"] for chunk in chunks).items()))
    query_counts_by_project = dict(sorted(Counter(query["project_id"] for query in queries).items()))
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "evaluator_version": EVALUATOR_VERSION,
        "dataset": {
            "dataset_id": manifest["dataset_id"],
            "dataset_revision": manifest["dataset_revision"],
            "dataset_sha256": dataset_sha,
            "classification": "SYNTHETIC_ONLY",
        },
        "retrieval_engine": {
            "identifier": RETRIEVAL_ENGINE_ID,
            "version": RETRIEVAL_ENGINE_VERSION,
            "configuration": {"k1": DEFAULT_K1, "b": DEFAULT_B, "top_k": TOP_K, "k_values": list(K_VALUES)},
            "index_partitioning": "PROJECT_AND_SPLIT_BEFORE_INDEX_STATISTICS",
        },
        "runtime": {"python_version": platform.python_version()},
        "evaluation_protocol": {
            "measured_from_actual_retrieval_outputs": True,
            "held_out_split": "evaluation",
            "quality_targets_apply_to_held_out_split_only": True,
            "relevance_labels_modified": False,
            "retrieval_tuning_performed": False,
            "authorized_results_only_for_metrics": True,
            "scope_assurance": "SYNTHETIC_DECLARED_SCOPE_NOT_AUTHENTICATED_TENANT_ISOLATION",
            "metric_aggregation": "MACRO_PER_QUERY_EXCEPT_PRECISION_IS_HITS_OVER_K_TIMES_QUERY_COUNT",
            "empty_result_denominators": {
                "precision": "all queries in each breakdown, fixed denominator K",
                "recall_hit_rate_mrr_ndcg": "answerable queries with non-empty relevance labels; failed retrievals score zero",
                "retrieval_coverage_at_10": "answerable queries; numerator has at least one authorized result",
                "unanswerable_empty_result_rate": "unanswerable queries; retrieval failures and invalid evidence do not count as successful abstentions",
            },
        },
        "counts": {
            "evaluated_query_count": len(queries),
            "evaluated_corpus_chunk_count": len(chunks),
            "query_count_by_split": query_counts_by_split,
            "corpus_chunk_count_by_split": corpus_counts_by_split,
            "query_count_by_project": query_counts_by_project,
            "corpus_chunk_count_by_project": corpus_counts_by_project,
            "index_partition_count": len(partitions),
            "duplicate_result_count": sum(row["duplicate_result_count"] for row in per_query),
            "invalid_result_evidence_count": sum(row["invalid_result_count"] for row in per_query),
            "retrieval_failure_count": sum(row["retrieval_error_count"] for row in per_query),
        },
        "index_partitions": partitions,
        "overall_metrics": _aggregate(per_query),
        "breakdowns": breakdowns,
        "isolation": isolation,
        "quality_targets": {metric: target for metric, target in QUALITY_TARGETS},
        "quality_gates": quality_gates,
        "failed_quality_gates": failed_quality_gates,
        "failed_queries": failed_queries,
        "per_query": per_query,
        "generation_metrics": {
            "faithfulness": "NOT_MEASURED",
            "answer_relevance": "NOT_MEASURED",
            "citation_accuracy": "NOT_MEASURED",
        },
        "research_reference": {
            "title": "AI 2027",
            "url": "https://ai-2027.com/",
            "publication_date": "2025-04-03",
            "publication_date_status": "TASK_PROVIDED_NOT_CONFIRMED_BY_HOMEPAGE",
            "classification": "SPECULATIVE_FORECASTING_REFERENCE",
            "license_status": "UNKNOWN",
            "content_ingestion": "DENIED",
            "use_boundary": "The forecasts are not empirical evidence about Devobs. The defensive controls in this evaluator are Devobs engineering choices, not attributed recommendations from the publication.",
        },
        "limitations": [
            "Synthetic relevance labels do not establish real-world retrieval quality or user satisfaction.",
            "The provisional Precision@5 target is compared with the existing fixed-K denominator; the report includes its label-density upper bound, and the threshold is not revised here.",
            "Declared project scopes are fixture controls, not authenticated authorization or runtime tenant isolation.",
            "CineForge-AI results are synthetic scenarios and do not verify CineForge-AI runtime architecture or capabilities.",
            "This retrieval-only evaluator does not measure generated-answer faithfulness, answer relevance, or citation accuracy.",
            "AI 2027 is speculative forecasting, not a technical standard, safety certification, or empirical Devobs evaluation.",
            "A successful evaluation grants no deployment, production, model, or data-ingestion authority.",
        ],
        "acceptance_status": acceptance_status,
        "execution_status": "COMPLETE",
        "volatile_timing": "NOT_RECORDED_IN_DETERMINISTIC_REPORT",
    }


def render_report(report: dict[str, Any]) -> str:
    try:
        return json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    except (TypeError, ValueError, RecursionError):
        _fail("report_serialization_invalid")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--queries", type=Path, default=DEFAULT_QUERIES)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)
    try:
        frozen_paths = {path.resolve(strict=False) for path in (DEFAULT_CORPUS, DEFAULT_QUERIES, DEFAULT_MANIFEST)}
        supplied_paths = (args.corpus.resolve(strict=False), args.queries.resolve(strict=False),
                          args.manifest.resolve(strict=False))
        if any(path in frozen_paths for path in supplied_paths):
            require_sealed_access()
        report = evaluate_dataset_bytes(
            _read_local_file(args.corpus, MAX_JSONL_BYTES),
            _read_local_file(args.queries, MAX_JSONL_BYTES),
            _read_local_file(args.manifest, MAX_MANIFEST_BYTES),
        )
        sys.stdout.write(render_report(report))
    except SealedAccessError as exc:
        print(f"synthetic RAG evaluation failed: {exc.code}", file=sys.stderr)
        return 2
    except RAGEvaluationError:
        print("synthetic RAG evaluation failed: validation_error", file=sys.stderr)
        return 2
    except Exception:
        print("synthetic RAG evaluation failed: internal_error", file=sys.stderr)
        return 2
    if report["acceptance_status"] == "PASS":
        return 0
    if report["acceptance_status"] == "BELOW_TARGET":
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
