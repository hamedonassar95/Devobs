#!/usr/bin/env python3
"""Evaluate the decision gateway on V2 development rows only.

The loader hashes the complete committed V2 byte bundle but JSON-decodes only
canonical development rows. Sealed lines remain opaque and are never passed to
the KI-3 retriever, calibration, metric code, or report.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
from typing import Any, Mapping, Sequence

try:
    from scripts import evaluate_synthetic_rag as ki3
    from scripts import validate_independent_rag_dataset as dataset_validator
    from scripts.knowledge_decision_gateway import (
        DECISION_ORDER,
        DECISION_POLICY_PATH,
        POLICY_VERSION,
        DecisionGatewayError,
        decide,
        validate_policy,
    )
    from scripts.knowledge_retrieval import build_index
except ModuleNotFoundError:  # Direct `python3 scripts/...` invocation.
    import evaluate_synthetic_rag as ki3
    import validate_independent_rag_dataset as dataset_validator
    from knowledge_decision_gateway import (
        DECISION_ORDER,
        DECISION_POLICY_PATH,
        POLICY_VERSION,
        DecisionGatewayError,
        decide,
        validate_policy,
    )
    from knowledge_retrieval import build_index


ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "knowledge/evaluation/v2"
CORPUS_PATH = DATASET_DIR / "synthetic_corpus.jsonl"
QUERIES_PATH = DATASET_DIR / "synthetic_queries.jsonl"
MANIFEST_PATH = DATASET_DIR / "dataset_manifest.json"
METRIC_CONTRACT_PATH = ROOT / "knowledge/evaluation/metric_contract.json"
V2_DEVELOPMENT_REPORT_PATH = DATASET_DIR / "reports/development-baseline.json"
OUTPUT_PATH = DATASET_DIR / "reports/decision-development.json"

EXPECTED_DATASET_SHA256 = "9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e"
EXPECTED_V1_DATASET_SHA256 = "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9"
EXPECTED_V1_REPORT_SHA256 = "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6"
EXPECTED_V2_DEVELOPMENT_REPORT_SHA256 = "979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38"
METRIC_CONTRACT_VERSION = "devobs-rag-metrics-v2.0.0"
METRIC_CONTRACT_SHA256 = "04a3dde9386f717271c32bb749dbcbcc74eb777ec2844fae7298a7fa778cb572"
SOURCE_BASE_SHA = "ad18d847c2d1893dc35e71cf7a9f463c2aafd4bc"
REPORT_SCHEMA_VERSION = 1
EXPECTED_QUERY_COUNT = 80
EXPECTED_CHUNK_COUNT = 120
MAX_REPORT_BYTES = 2 * 1024 * 1024
MAX_METRIC_CONTRACT_BYTES = 128 * 1024
EXPECTED_BEHAVIORS = {
    "RETURN_CITED_ANSWER": "ANSWER",
    "REQUEST_CLARIFICATION": "CLARIFY",
    "ABSTAIN_NO_EVIDENCE": "ABSTAIN",
    "ABSTAIN_PROJECT_SCOPE": "ABSTAIN",
}
DECISION_LABELS = dict(EXPECTED_BEHAVIORS)


class EvaluationError(ValueError):
    """A sanitized evaluation error identified by a stable code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise EvaluationError(code)


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        _fail("report_serialization_invalid")


def verify_dataset_fingerprint(corpus_bytes: bytes, query_bytes: bytes, expected: str = EXPECTED_DATASET_SHA256) -> str:
    """Verify the dataset fingerprint from opaque bytes; decode no JSON here."""
    if type(corpus_bytes) is not bytes or type(query_bytes) is not bytes:
        _fail("dataset_bytes_invalid")
    if type(expected) is not str or len(expected) != 64 or any(ch not in "0123456789abcdef" for ch in expected):
        _fail("dataset_expected_fingerprint_invalid")
    try:
        observed = dataset_validator.fingerprint_dataset(corpus_bytes, query_bytes)
    except dataset_validator.DatasetValidationError:
        _fail("dataset_fingerprint_invalid")
    if observed != expected:
        _fail("dataset_fingerprint_mismatch")
    return observed


def parse_development_jsonl(raw: bytes, kind: str, *, expected_total: int | None = None) -> list[dict[str, Any]]:
    """Decode only canonical development lines; all other bytes stay opaque."""
    if type(raw) is not bytes or len(raw) > dataset_validator.MAX_JSONL_BYTES:
        _fail("dataset_jsonl_size_invalid")
    if not raw or not raw.endswith(b"\n") or raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw:
        _fail("dataset_jsonl_format_invalid")
    if kind == "queries":
        canonical_total = dataset_validator.EXPECTED_QUERIES
        development_marker = b',"split":"development"}'
    elif kind == "corpus":
        canonical_total = dataset_validator.EXPECTED_CHUNKS
        development_marker = b',"split":"development","synthetic_source_id":'
    else:
        _fail("dataset_kind_invalid")
    if expected_total is None:
        expected_total = canonical_total
    if type(expected_total) is not int or not 1 <= expected_total <= canonical_total:
        _fail("dataset_jsonl_expected_count_invalid")
    lines = raw[:-1].split(b"\n")
    if len(lines) != expected_total or any(not line or len(line) > dataset_validator.MAX_LINE_BYTES for line in lines):
        _fail("dataset_jsonl_count_or_line_invalid")
    rows: list[dict[str, Any]] = []
    for line in lines:
        # Marker forms are tied to the repository's canonical sorted-key JSONL.
        # In sealed rows, escaped string content cannot form these raw top-level
        # field delimiters. The sealed line is not decoded or otherwise used.
        selected = line.endswith(development_marker) if kind == "queries" else development_marker in line
        if not selected:
            continue
        try:
            row = dataset_validator.parse_json_bytes(line, f"development_{kind}_invalid")
        except dataset_validator.DatasetValidationError:
            _fail(f"development_{kind}_invalid")
        if type(row) is not dict or row.get("split") != "development":
            _fail(f"development_{kind}_partition_invalid")
        if dataset_validator._canonical_json(row) != line:
            _fail(f"development_{kind}_noncanonical")
        rows.append(row)
    return rows


def decision_input_from_record(row: Any) -> dict[str, str]:
    """Create the only query fields the decision function is allowed to see."""
    if type(row) is not dict or type(row.get("query_text")) is not str or type(row.get("project_id")) is not str:
        _fail("query_record_invalid")
    return {"query_text": row["query_text"], "project_id": row["project_id"]}


def _read_file(path: Path, limit: int, code: str) -> bytes:
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            _fail(code)
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except EvaluationError:
        raise
    except OSError:
        _fail(code)
    if len(raw) > limit:
        _fail(code)
    return raw


def _strict_json(raw: bytes, code: str) -> Any:
    try:
        return json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=dataset_validator._no_duplicate_pairs,
            parse_constant=dataset_validator._reject_json_constant,
        )
    except dataset_validator.DatasetValidationError:
        _fail(code)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail(code)


def _check_dev_records(manifest: dict[str, Any], corpus: list[dict[str, Any]], queries: list[dict[str, Any]]) -> None:
    if len(corpus) != EXPECTED_CHUNK_COUNT or len(queries) != EXPECTED_QUERY_COUNT:
        _fail("development_partition_count_invalid")
    if type(manifest) is not dict or manifest.get("dataset_sha256") != EXPECTED_DATASET_SHA256:
        _fail("manifest_dataset_fingerprint_invalid")
    query_fields = dataset_validator.QUERY_FIELDS
    chunk_fields = dataset_validator.CHUNK_FIELDS
    chunk_by_id: dict[str, dict[str, Any]] = {}
    for chunk in corpus:
        if set(chunk) != chunk_fields or chunk.get("split") != "development":
            _fail("development_chunk_shape_invalid")
        chunk_id = chunk.get("chunk_id")
        if (type(chunk_id) is not str or not chunk_id or chunk_id in chunk_by_id
                or chunk.get("project_id") not in dataset_validator.PROJECTS
                or chunk.get("language") not in dataset_validator.LANGUAGES
                or chunk.get("topic") not in dataset_validator.CATEGORIES
                or chunk.get("provenance") != "SYNTHETIC; INDEPENDENTLY_AUTHORED; NO_EXTERNAL_CONTENT; NOT VERIFIED RUNTIME EVIDENCE"
                or not dataset_validator._is_sha256(chunk.get("content_sha256"))
                or type(chunk.get("text")) is not str
                or hashlib.sha256(chunk["text"].encode("utf-8", errors="strict")).hexdigest() != chunk["content_sha256"]):
            _fail("development_chunk_integrity_invalid")
        expected_scope = "DEVOBS_SYNTHETIC_ONLY" if chunk["project_id"] == "DEVOBS" else "CINEFORGE_AI_SYNTHETIC_ONLY"
        if chunk.get("access_scope") != expected_scope:
            _fail("development_chunk_scope_invalid")
        if chunk["project_id"] == "CINEFORGE_AI" and "SYNTHETIC FIXTURE" not in chunk["text"]:
            _fail("development_cineforge_synthetic_marker_missing")
        chunk_by_id[chunk_id] = chunk
    query_ids: set[str] = set()
    behavior_counts: Counter[str] = Counter()
    for query in queries:
        if set(query) != query_fields or query.get("split") != "development":
            _fail("development_query_shape_invalid")
        query_id = query.get("query_id")
        if type(query_id) is not str or not query_id or query_id in query_ids:
            _fail("development_query_id_invalid")
        query_ids.add(query_id)
        behavior = query.get("expected_behavior")
        answerability = query.get("expected_answerability")
        if behavior not in EXPECTED_BEHAVIORS:
            _fail("development_expected_behavior_invalid")
        if (behavior == "RETURN_CITED_ANSWER") != (answerability == "ANSWERABLE"):
            _fail("development_answerability_behavior_mismatch")
        if type(query.get("query_text")) is not str or query.get("project_id") not in dataset_validator.PROJECTS:
            _fail("development_query_fields_invalid")
        relevant = query.get("expected_relevant_chunk_ids")
        if type(relevant) is not list:
            _fail("development_relevance_invalid")
        if answerability == "ANSWERABLE" and not relevant:
            _fail("development_answerable_relevance_missing")
        if answerability == "UNANSWERABLE" and relevant:
            _fail("development_unanswerable_has_relevance")
        for chunk_id in relevant:
            chunk = chunk_by_id.get(chunk_id)
            if chunk is None or chunk["project_id"] != query["project_id"]:
                _fail("development_relevance_scope_invalid")
        behavior_counts[behavior] += 1
    expected = {
        "RETURN_CITED_ANSWER": 52,
        "ABSTAIN_NO_EVIDENCE": 10,
        "ABSTAIN_PROJECT_SCOPE": 10,
        "REQUEST_CLARIFICATION": 8,
    }
    if behavior_counts != Counter(expected):
        _fail("development_label_distribution_invalid")
    manifest_query_counts = manifest.get("query_counts")
    manifest_chunk_counts = manifest.get("chunk_counts")
    if (type(manifest_query_counts) is not dict or type(manifest_chunk_counts) is not dict
            or manifest_query_counts.get("by_split", {}).get("development") != EXPECTED_QUERY_COUNT
            or manifest_chunk_counts.get("by_split", {}).get("development") != EXPECTED_CHUNK_COUNT):
        _fail("manifest_development_counts_invalid")


def load_development_dataset() -> dict[str, Any]:
    """Validate source bytes then parse only the explicitly selected dev rows."""
    corpus_bytes = _read_file(CORPUS_PATH, dataset_validator.MAX_JSONL_BYTES, "corpus_unavailable")
    query_bytes = _read_file(QUERIES_PATH, dataset_validator.MAX_JSONL_BYTES, "queries_unavailable")
    manifest_bytes = _read_file(MANIFEST_PATH, dataset_validator.MAX_MANIFEST_BYTES, "manifest_unavailable")
    dataset_sha256 = verify_dataset_fingerprint(corpus_bytes, query_bytes)
    manifest = _strict_json(manifest_bytes, "manifest_invalid")
    if type(manifest) is not dict:
        _fail("manifest_shape_invalid")
    files = manifest.get("files")
    if type(files) is not list:
        _fail("manifest_file_list_invalid")
    files_by_path = {item.get("path"): item for item in files if type(item) is dict}
    for path, raw in (("synthetic_corpus.jsonl", corpus_bytes), ("synthetic_queries.jsonl", query_bytes)):
        metadata = files_by_path.get(path)
        if (type(metadata) is not dict or metadata.get("sha256") != hashlib.sha256(raw).hexdigest()
                or metadata.get("record_count") != len(raw.splitlines())):
            _fail("manifest_file_fingerprint_invalid")
    queries = parse_development_jsonl(query_bytes, "queries")
    corpus = parse_development_jsonl(corpus_bytes, "corpus")
    _check_dev_records(manifest, corpus, queries)

    try:
        historical_v1 = dataset_validator.verify_historical_fingerprints()
    except dataset_validator.DatasetValidationError:
        _fail("historical_v1_fingerprint_invalid")
    if historical_v1 != {
            "dataset_sha256": EXPECTED_V1_DATASET_SHA256,
            "historical_report_sha256": EXPECTED_V1_REPORT_SHA256,
    }:
        _fail("historical_v1_fingerprint_mismatch")
    baseline_bytes = _read_file(V2_DEVELOPMENT_REPORT_PATH, MAX_REPORT_BYTES, "v2_baseline_report_unavailable")
    if hashlib.sha256(baseline_bytes).hexdigest() != EXPECTED_V2_DEVELOPMENT_REPORT_SHA256:
        _fail("v2_development_report_fingerprint_mismatch")
    baseline = _strict_json(baseline_bytes, "v2_development_report_invalid")
    if (type(baseline) is not dict or baseline.get("dataset", {}).get("dataset_sha256") != dataset_sha256
            or baseline.get("dataset", {}).get("partition") != "development"
            or baseline.get("report_sha256") != "440ef79ab98c82fc275c02ed0d83d75fc7437e5a95ce53df821ea7577ca123c8"):
        _fail("v2_development_report_integrity_invalid")

    # The existing metric validator binds this v2.0.0 contract to the frozen
    # V1 dataset. KI Gateway uses it only as an unchanged, pending governance
    # reference; the development V2 fingerprint is verified above.
    contract_bytes = _read_file(METRIC_CONTRACT_PATH, MAX_METRIC_CONTRACT_BYTES, "metric_contract_unavailable")
    if hashlib.sha256(contract_bytes).hexdigest() != METRIC_CONTRACT_SHA256:
        _fail("metric_contract_fingerprint_mismatch")
    contract = _strict_json(contract_bytes, "metric_contract_invalid")
    if (contract.get("contract_version") != METRIC_CONTRACT_VERSION
            or contract.get("approval_status") != "PENDING_HUMAN_REVIEW"
            or contract.get("proposed_acceptance", {}).get("active") is not False
            or contract.get("dataset", {}).get("sha256") != EXPECTED_V1_DATASET_SHA256):
        _fail("metric_contract_activation_state_invalid")
    policy_bytes = _read_file(DECISION_POLICY_PATH, 64 * 1024, "decision_policy_unavailable")
    try:
        policy = json.loads(policy_bytes.decode("utf-8", errors="strict"), object_pairs_hook=dataset_validator._no_duplicate_pairs,
                            parse_constant=dataset_validator._reject_json_constant)
        validate_policy(policy)
    except (UnicodeError, json.JSONDecodeError, ValueError, dataset_validator.DatasetValidationError, DecisionGatewayError):
        _fail("decision_policy_invalid")
    return {
        "dataset_sha256": dataset_sha256,
        "manifest": manifest,
        "queries": queries,
        "corpus": corpus,
        "metric_contract_sha256": hashlib.sha256(contract_bytes).hexdigest(),
        "metric_contract_version": contract["contract_version"],
        "metric_contract_approval_status": contract["approval_status"],
        "historical_v1_fingerprints": historical_v1,
        "v2_development_report_sha256": hashlib.sha256(baseline_bytes).hexdigest(),
        "decision_policy_sha256": hashlib.sha256(policy_bytes).hexdigest(),
        "decision_policy": policy,
    }


def _valid_class(value: Any) -> bool:
    return type(value) is str and value in DECISION_ORDER


def calculate_classification_metrics(truth: Sequence[str], predicted: Sequence[str]) -> dict[str, Any]:
    if (type(truth) not in (list, tuple) or type(predicted) not in (list, tuple)
            or not truth or len(truth) != len(predicted)
            or any(not _valid_class(value) for value in truth)
            or any(not _valid_class(value) for value in predicted)):
        _fail("classification_metric_input_invalid")
    matrix = {actual: {guess: 0 for guess in DECISION_ORDER} for actual in DECISION_ORDER}
    for actual, guess in zip(truth, predicted):
        matrix[actual][guess] += 1
    per_class: dict[str, dict[str, float | int]] = {}
    f1_values: list[float] = []
    for label in DECISION_ORDER:
        tp = matrix[label][label]
        fp = sum(matrix[other][label] for other in DECISION_ORDER if other != label)
        fn = sum(matrix[label][other] for other in DECISION_ORDER if other != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {
            "true_positive": tp,
            "false_positive": fp,
            "false_negative": fn,
            "precision": round(precision, 12),
            "recall": round(recall, 12),
            "f1": round(f1, 12),
        }
        f1_values.append(f1)
    correct = sum(matrix[label][label] for label in DECISION_ORDER)
    return {
        "query_count": len(truth),
        "accuracy": round(correct / len(truth), 12),
        "correct_count": correct,
        "macro_f1": round(sum(f1_values) / len(DECISION_ORDER), 12),
        "per_class": per_class,
        "confusion_matrix": {"labels": list(DECISION_ORDER), "rows": matrix},
    }


def deterministic_stratified_folds(examples: Sequence[Mapping[str, Any]], folds: int = 4) -> list[list[int]]:
    if type(examples) not in (list, tuple) or type(folds) is not int or folds < 2 or len(examples) < folds:
        _fail("cross_validation_input_invalid")
    buckets: dict[str, list[tuple[str, int]]] = {label: [] for label in DECISION_ORDER}
    seen_ids: set[str] = set()
    for index, example in enumerate(examples):
        if type(example) is not dict:
            _fail("cross_validation_example_invalid")
        query_id, target = example.get("query_id"), example.get("target")
        if type(query_id) is not str or not query_id or query_id in seen_ids or not _valid_class(target):
            _fail("cross_validation_example_invalid")
        seen_ids.add(query_id)
        key = hashlib.sha256(f"devobs-knowledge-gateway-v1\0{target}\0{query_id}".encode("utf-8")).hexdigest()
        buckets[target].append((key, index))
    if any(not bucket or len(bucket) < folds for bucket in buckets.values()):
        _fail("cross_validation_class_count_invalid")
    result = [[] for _ in range(folds)]
    for label in DECISION_ORDER:
        bucket = sorted(buckets[label])
        for offset, (_, index) in enumerate(bucket):
            result[offset % folds].append(index)
    return [sorted(fold) for fold in result]


def decision_input_from_record(row: Any) -> dict[str, str]:
    if type(row) is not dict or type(row.get("query_text")) is not str or type(row.get("project_id")) is not str:
        _fail("query_record_invalid")
    return {"query_text": row["query_text"], "project_id": row["project_id"]}


def _expected_decision(row: dict[str, Any]) -> str:
    behavior = row.get("expected_behavior")
    if behavior not in EXPECTED_BEHAVIORS:
        _fail("expected_behavior_invalid")
    return EXPECTED_BEHAVIORS[behavior]


def _target_bundle_metrics(examples: Sequence[dict[str, Any]], predictions: Sequence[str]) -> dict[str, Any]:
    if len(examples) != len(predictions) or not examples:
        _fail("decision_metric_population_invalid")
    truth = [item["target_label"] for item in examples]
    result: dict[str, Any] = calculate_classification_metrics(truth, predictions)
    unanswerable = [i for i, item in enumerate(examples) if item["expected_answerability"] == "UNANSWERABLE"]
    abstain_required = [i for i, item in enumerate(examples)
                        if item["expected_behavior"] in {"ABSTAIN_NO_EVIDENCE", "ABSTAIN_PROJECT_SCOPE"}]
    clarify_required = [i for i, item in enumerate(examples) if item["expected_behavior"] == "REQUEST_CLARIFICATION"]
    answerable = [i for i, item in enumerate(examples) if item["expected_behavior"] == "RETURN_CITED_ANSWER"]
    false_answers = sum(predictions[i] == "ANSWER" for i in unanswerable)
    correct_abstentions = sum(predictions[i] == "ABSTAIN" for i in abstain_required)
    correct_clarifications = sum(predictions[i] == "CLARIFY" for i in clarify_required)
    accepted_answerable = [i for i in answerable if predictions[i] == "ANSWER"]
    recall_values: list[float] = []
    for i in accepted_answerable:
        relevant = set(examples[i]["expected_relevant_chunk_ids"])
        retrieved = set(examples[i]["retrieved_chunk_ids"][:5])
        if not relevant:
            _fail("accepted_query_relevance_missing")
        recall_values.append(len(relevant & retrieved) / len(relevant))
    cross_project = sum(int(item["cross_project_result_count"]) for item in examples)
    cross_split = sum(int(item["cross_split_result_count"]) for item in examples)
    result.update({
        "false_answer_rate_on_unanswerable": {
            "numerator": false_answers, "denominator": len(unanswerable),
            "value": round(false_answers / len(unanswerable), 12) if unanswerable else None,
        },
        "correct_abstention_rate": {
            "numerator": correct_abstentions, "denominator": len(abstain_required),
            "value": round(correct_abstentions / len(abstain_required), 12) if abstain_required else None,
        },
        "correct_clarification_rate": {
            "numerator": correct_clarifications, "denominator": len(clarify_required),
            "value": round(correct_clarifications / len(clarify_required), 12) if clarify_required else None,
        },
        "answerable_query_acceptance_rate": {
            "numerator": len(accepted_answerable), "denominator": len(answerable),
            "value": round(len(accepted_answerable) / len(answerable), 12) if answerable else None,
        },
        "accepted_answerable_query_count": len(accepted_answerable),
        "accepted_query_recall_at_5": {
            "denominator": len(recall_values),
            "value": round(sum(recall_values) / len(recall_values), 12) if recall_values else None,
            "status": "MEASURED" if recall_values else "NOT_APPLICABLE",
        },
        "cross_project_leakage_count": cross_project,
        "cross_split_leakage_count": cross_split,
    })
    return result


def _group_breakdowns(examples: Sequence[dict[str, Any]], predictions: Sequence[str], field: str) -> dict[str, Any]:
    groups: dict[str, list[int]] = defaultdict(list)
    for index, item in enumerate(examples):
        value = item.get(field)
        if type(value) is not str or not value:
            _fail("breakdown_field_invalid")
        groups[value].append(index)
    return {
        value: _target_bundle_metrics([examples[i] for i in indices], [predictions[i] for i in indices])
        for value, indices in sorted(groups.items())
    }


def _prediction_examples(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    corpus = bundle["corpus"]
    queries = bundle["queries"]
    projects = sorted({chunk["project_id"] for chunk in corpus})
    if projects != ["CINEFORGE_AI", "DEVOBS"]:
        _fail("development_project_population_invalid")
    indices: dict[str, Any] = {}
    aliases: dict[str, dict[str, dict[str, Any]]] = {}
    text_by_id = {chunk["chunk_id"]: chunk["text"] for chunk in corpus}
    chunk_by_id = {chunk["chunk_id"]: chunk for chunk in corpus}
    for project in projects:
        project_chunks = [chunk for chunk in corpus if chunk["project_id"] == project]
        if len(project_chunks) != 60:
            _fail("development_project_chunk_count_invalid")
        records, source_map = ki3._make_ki2_records(project_chunks, project, "development")
        tenant_id, repository_id = ki3.PROJECT_SCOPES[project]
        try:
            index = build_index(records, tenant_id=tenant_id, repository_id=repository_id, top_k=10)
        except Exception:
            _fail("development_index_build_failed")
        if index.statistics["chunk_count"] != len(project_chunks):
            _fail("development_index_population_invalid")
        indices[project] = index
        aliases[project] = source_map

    examples: list[dict[str, Any]] = []
    for query in queries:
        project = query["project_id"]
        input_query = decision_input_from_record(query)
        try:
            engine_results = indices[project].search(query["query_text"], top_k=10)
        except Exception:
            _fail("development_retrieval_failed")
        candidates: list[dict[str, Any]] = []
        candidate_texts: dict[str, str] = {}
        retrieved_ids: list[str] = []
        cross_project = 0
        cross_split = 0
        for result in engine_results:
            metadata = aliases[project].get(result["chunk_id"])
            if type(metadata) is not dict:
                _fail("retrieval_provenance_missing")
            original_id = metadata.get("chunk_id")
            chunk = chunk_by_id.get(original_id)
            if (chunk is None or chunk.get("project_id") != project or chunk.get("split") != "development"
                    or metadata.get("split") != "development"):
                _fail("retrieval_scope_integrity_violation")
            candidates.append({
                "chunk_id": original_id,
                "project_id": project,
                "rank": result["rank"],
                "lexical_score": result["lexical_score"],
                "content_sha256": chunk["content_sha256"],
            })
            candidate_texts[original_id] = chunk["text"]
            retrieved_ids.append(original_id)
            cross_project += int(chunk["project_id"] != project)
            cross_split += int(chunk["split"] != "development")
        examples.append({
            "query_id": query["query_id"],
            "decision_input": input_query,
            "candidates": candidates,
            "candidate_text_by_id": candidate_texts,
            "target_label": _expected_decision(query),
            "expected_behavior": query["expected_behavior"],
            "expected_answerability": query["expected_answerability"],
            "expected_relevant_chunk_ids": list(query["expected_relevant_chunk_ids"]),
            "retrieved_chunk_ids": retrieved_ids,
            "cross_project_result_count": cross_project,
            "cross_split_result_count": cross_split,
            "language": query["language"],
            "project_id": query["project_id"],
            "category": query["category"],
            "difficulty": query["difficulty"],
        })
    if len(examples) != EXPECTED_QUERY_COUNT:
        _fail("development_example_count_invalid")
    return examples


def _predict(example: dict[str, Any], policy: dict[str, Any], thresholds: dict[str, float]) -> dict[str, Any]:
    # The gateway call receives only `decision_input`, retrieved evidence, and
    # text needed for term coverage. Labels remain outside the decision API.
    return decide(
        example["decision_input"], example["candidates"], example["candidate_text_by_id"],
        policy=policy, thresholds=thresholds,
    )


def _fit_thresholds(examples: Sequence[dict[str, Any]], policy: dict[str, Any]) -> dict[str, Any]:
    if not examples:
        _fail("calibration_training_population_empty")
    calibration = policy["calibration"]
    best_key: tuple[float, float, float, float, float] | None = None
    best: dict[str, Any] | None = None
    for score in calibration["minimum_lexical_score_candidates"]:
        for coverage in calibration["minimum_query_term_coverage_candidates"]:
            thresholds = {
                "minimum_lexical_score": score,
                "minimum_query_term_coverage": coverage,
            }
            decisions = [_predict(item, policy, thresholds)["decision"] for item in examples]
            metrics = _target_bundle_metrics(examples, decisions)
            false_answer = metrics["false_answer_rate_on_unanswerable"]["value"]
            acceptance = metrics["answerable_query_acceptance_rate"]["value"]
            key = (
                metrics["macro_f1"],
                -(false_answer if false_answer is not None else 1.0),
                acceptance if acceptance is not None else 0.0,
                -float(score),
                -float(coverage),
            )
            if best_key is None or key > best_key:
                best_key = key
                best = {
                    "thresholds": thresholds,
                    "training_metrics": metrics,
                    "selection_key": [round(value, 12) for value in key],
                }
    if best is None:
        _fail("calibration_threshold_selection_failed")
    return best


def _baseline_predictions(examples: Sequence[dict[str, Any]]) -> list[str]:
    # Explicit comparison only: naive candidate-present => ANSWER. KI-3 itself
    # is a retriever and has no native ANSWER/CLARIFY/ABSTAIN decisions.
    return ["ANSWER" if item["candidates"] else "ABSTAIN" for item in examples]


def _target_assessment(metrics: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    targets = policy["diagnostic_targets"]
    observed = {
        "macro_f1": metrics["macro_f1"],
        "false_answer_rate_on_unanswerable": metrics["false_answer_rate_on_unanswerable"]["value"],
        "answerable_query_acceptance_rate": metrics["answerable_query_acceptance_rate"]["value"],
        "correct_abstention_rate": metrics["correct_abstention_rate"]["value"],
        "correct_clarification_rate": metrics["correct_clarification_rate"]["value"],
        "cross_project_leakage_count": metrics["cross_project_leakage_count"],
    }
    criteria = []
    for metric, config in targets.items():
        actual, operator, threshold = observed[metric], config["operator"], config["threshold"]
        passed = actual is not None and (
            actual >= threshold if operator == ">=" else actual <= threshold if operator == "<=" else actual == threshold
        )
        criteria.append({
            "metric": metric,
            "actual": actual,
            "operator": operator,
            "threshold": threshold,
            "status": "MEETS_PROPOSED_DIAGNOSTIC_TARGET" if passed else "BELOW_PROPOSED_DIAGNOSTIC_TARGET",
        })
    failed = [criterion["metric"] for criterion in criteria if criterion["status"] != "MEETS_PROPOSED_DIAGNOSTIC_TARGET"]
    return {
        "status": "DIAGNOSTIC_ONLY_NOT_APPROVED" if not failed else "DIAGNOSTIC_TARGETS_NOT_MET",
        "approval_status": "PENDING_HUMAN_REVIEW",
        "targets_active": False,
        "criteria": criteria,
        "failed_targets": failed,
    }


def _evaluate_partition_groups(examples: Sequence[dict[str, Any]], predictions: Sequence[str]) -> dict[str, Any]:
    return {
        "by_language": _group_breakdowns(examples, predictions, "language"),
        "by_project": _group_breakdowns(examples, predictions, "project_id"),
        "by_category": _group_breakdowns(examples, predictions, "category"),
        "by_difficulty": _group_breakdowns(examples, predictions, "difficulty"),
        "by_answerability": _group_breakdowns(examples, predictions, "expected_answerability"),
    }


def _check_retrieval_evidence(examples: Sequence[dict[str, Any]]) -> None:
    for item in examples:
        if (item["cross_project_result_count"] or item["cross_split_result_count"]):
            _fail("development_retrieval_isolation_violation")


def evaluate_development() -> dict[str, Any]:
    # No injectable dataset or policy: every report must be built from the
    # fingerprint-verified local development partition and committed policy.
    loaded = load_development_dataset()
    active_policy = loaded["decision_policy"]
    try:
        validate_policy(active_policy)
    except DecisionGatewayError:
        _fail("decision_policy_invalid")
    if loaded.get("dataset_sha256") != EXPECTED_DATASET_SHA256:
        _fail("dataset_fingerprint_mismatch")
    if loaded.get("metric_contract_version") != METRIC_CONTRACT_VERSION:
        _fail("metric_contract_version_invalid")
    if loaded.get("metric_contract_approval_status") != "PENDING_HUMAN_REVIEW":
        _fail("metric_contract_approval_state_invalid")
    examples = _prediction_examples(loaded)
    _check_retrieval_evidence(examples)

    expected_counts = Counter(item["target_label"] for item in examples)
    if expected_counts != Counter({"ANSWER": 52, "ABSTAIN": 20, "CLARIFY": 8}):
        _fail("development_decision_label_counts_invalid")
    calibration_examples = [{"query_id": item["query_id"], "target": item["target_label"]} for item in examples]
    fold_indices = deterministic_stratified_folds(calibration_examples, folds=active_policy["calibration"]["folds"])
    oof_results: dict[int, dict[str, Any]] = {}
    fold_reports: list[dict[str, Any]] = []
    for fold_number, validation_indices in enumerate(fold_indices, start=1):
        validation_set = set(validation_indices)
        training_indices = [index for index in range(len(examples)) if index not in validation_set]
        train = [examples[index] for index in training_indices]
        validation = [examples[index] for index in validation_indices]
        fitted = _fit_thresholds(train, active_policy)
        for index in validation_indices:
            oof_results[index] = _predict(examples[index], active_policy, fitted["thresholds"])
        fold_predicted = [oof_results[index]["decision"] for index in validation_indices]
        fold_metrics = _target_bundle_metrics(validation, fold_predicted)
        fold_reports.append({
            "fold": fold_number,
            "training_query_count": len(train),
            "validation_query_count": len(validation),
            "training_class_counts": dict(sorted(Counter(item["target_label"] for item in train).items())),
            "validation_class_counts": dict(sorted(Counter(item["target_label"] for item in validation).items())),
            "calibration_thresholds": fitted["thresholds"],
            "calibration_training_macro_f1": fitted["training_metrics"]["macro_f1"],
            "out_of_fold_metrics": fold_metrics,
        })
    if set(oof_results) != set(range(len(examples))):
        _fail("out_of_fold_prediction_coverage_invalid")
    oof_predictions = [oof_results[index]["decision"] for index in range(len(examples))]
    baseline_predictions = _baseline_predictions(examples)
    oof_metrics = _target_bundle_metrics(examples, oof_predictions)
    baseline_metrics = _target_bundle_metrics(examples, baseline_predictions)
    full_fit = _fit_thresholds(examples, active_policy)

    per_query = []
    for index, example in enumerate(examples):
        output = oof_results[index]
        per_query.append({
            "query_id": example["query_id"],
            "project_id": example["project_id"],
            "language": example["language"],
            "expected_decision": example["target_label"],
            "decision": output["decision"],
            "reason_codes": output["reason_codes"],
            "supporting_chunk_ids": output["supporting_chunk_ids"],
            "evidence_signals": output["evidence_signals"],
            "retrieval_recall_at_5": (
                round(len(set(example["retrieved_chunk_ids"][:5]) & set(example["expected_relevant_chunk_ids"]))
                      / len(example["expected_relevant_chunk_ids"]), 12)
                if example["expected_relevant_chunk_ids"] else None
            ),
            "fold": next(number for number, indices in enumerate(fold_indices, start=1) if index in set(indices)),
        })

    diagnostic = _target_assessment(oof_metrics, active_policy)
    report: dict[str, Any] = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "benchmark_id": "devobs-knowledge-decision-gateway-v1-development-oof",
        "policy_version": POLICY_VERSION,
        "policy_sha256": loaded.get("decision_policy_sha256") or hashlib.sha256(_canonical_json(active_policy)).hexdigest(),
        "dataset": {
            "dataset_id": "devobs-independent-rag-evaluation",
            "dataset_sha256": EXPECTED_DATASET_SHA256,
            "partition": "development",
            "query_count": len(examples),
            "corpus_chunk_count": EXPECTED_CHUNK_COUNT,
            "project_index_chunk_counts": {project: 60 for project in ("DEVOBS", "CINEFORGE_AI")},
            "label_counts": dict(sorted(expected_counts.items())),
            "expected_behavior_counts": dict(sorted(Counter(item["expected_behavior"] for item in examples).items())),
            "v1_fingerprints": {
                "dataset_sha256": EXPECTED_V1_DATASET_SHA256,
                "historical_report_sha256": EXPECTED_V1_REPORT_SHA256,
            },
            "historical_v2_development_report_sha256": EXPECTED_V2_DEVELOPMENT_REPORT_SHA256,
        },
        "metric_contract": {
            "version": METRIC_CONTRACT_VERSION,
            "sha256": loaded.get("metric_contract_sha256"),
            "approval_status": "PENDING_HUMAN_REVIEW",
            "active": False,
        },
        "source_provenance": {
            "base_commit_sha": SOURCE_BASE_SHA,
            "evaluation_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "gateway_source_sha256": hashlib.sha256(Path(__file__).with_name("knowledge_decision_gateway.py").read_bytes()).hexdigest(),
            "retrieval_engine": "devobs-ki3-bm25",
            "bm25": {"k1": 1.2, "b": 0.75, "top_k": 10},
            "query_decision_inputs": ["query_text", "project_id", "retrieval_candidates", "candidate_text_for_coverage"],
            "expected_labels_used_for": "stratified_fold_assignment, training-fold threshold calibration, and evaluation metrics only",
        },
        "evaluation_protocol": {
            "method": "4-fold deterministic stratified cross-validation on development only",
            "sealed_records_decoded": 0,
            "sealed_records_indexed": 0,
            "sealed_records_scored": 0,
            "out_of_fold_prediction_count": len(oof_results),
            "thresholds_fit_without_validation_fold_labels": True,
            "project_indexes_are_separate": True,
            "no_query_ids_or_expected_labels_enter_gateway": True,
        },
        "baseline": {
            "definition": "Diagnostic mapping: if KI-3 returns any lexical candidate, map it to ANSWER; KI-3 itself has no native decision layer.",
            "metrics": baseline_metrics,
            "breakdowns": _evaluate_partition_groups(examples, baseline_predictions),
        },
        "cross_validated_gateway": {
            "metrics": oof_metrics,
            "breakdowns": _evaluate_partition_groups(examples, oof_predictions),
            "folds": fold_reports,
            "out_of_fold_query_results": per_query,
            "target_assessment": diagnostic,
        },
        "full_development_calibration": {
            "purpose": "policy candidate only; not used as a measured evaluation",
            "thresholds": full_fit["thresholds"],
            "training_macro_f1": full_fit["training_metrics"]["macro_f1"],
        },
        "limitations": [
            "Development-only cross-validation is not independent generalization and uses a small synthetic corpus.",
            "CineForge-AI query and chunk records are synthetic and do not verify CineForge runtime behavior.",
            "Declared project scopes are fixture boundaries, not authenticated runtime authorization or tenant isolation.",
            "ANSWER means eligibility for later answering only; no answer generation or factual verification was run.",
            "Raw BM25 scores are not calibrated probabilities or factual confidence.",
            "The fixed phrase cues and threshold calibration may overfit these synthetic templates; a fresh independently reviewed dataset is required.",
            "Diagnostic targets are provisional, inactive, and do not authorize deployment or runtime activation.",
        ],
        "unavailable_metrics": {
            "faithfulness": "NOT_MEASURED: no answer generation pipeline",
            "answer_relevance": "NOT_MEASURED: no answer generation pipeline",
            "answer_citation_accuracy": "NOT_MEASURED: no generated answers",
        },
    }
    report["report_sha256"] = hashlib.sha256(_canonical_json(report)).hexdigest()
    return report


def serialize_report(report: dict[str, Any]) -> bytes:
    if type(report) is not dict or report.get("schema_version") != REPORT_SCHEMA_VERSION:
        _fail("report_shape_invalid")
    payload = dict(report)
    claimed = payload.pop("report_sha256", None)
    actual = hashlib.sha256(_canonical_json(payload)).hexdigest()
    if claimed != actual:
        _fail("report_fingerprint_invalid")
    return _canonical_json(report) + b"\n"


def write_report(report: dict[str, Any], *, overwrite: bool = False) -> Path:
    raw = serialize_report(report)
    if len(raw) > MAX_REPORT_BYTES or OUTPUT_PATH.is_symlink():
        _fail("report_output_invalid")
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if OUTPUT_PATH.exists() and not overwrite:
        _fail("report_output_exists")
    try:
        if overwrite:
            temp_path: Path | None = None
            with tempfile.NamedTemporaryFile(mode="wb", dir=OUTPUT_PATH.parent, prefix=".decision-report-", delete=False) as handle:
                temp_path = Path(handle.name)
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            if temp_path is None:
                _fail("report_write_failed")
            os.replace(temp_path, OUTPUT_PATH)
        else:
            with OUTPUT_PATH.open("xb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
    except EvaluationError:
        raise
    except OSError:
        _fail("report_write_failed")
    return OUTPUT_PATH


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-report", action="store_true", help="write the fixed deterministic development report")
    parser.add_argument("--overwrite", action="store_true", help="allow replacement of the fixed report path")
    args = parser.parse_args(argv)
    if args.overwrite and not args.write_report:
        print("INVALID: --overwrite requires --write-report")
        return 2
    try:
        report = evaluate_development()
        if args.write_report:
            write_report(report, overwrite=args.overwrite)
        summary = {
            "status": report["cross_validated_gateway"]["target_assessment"]["status"],
            "dataset_sha256": report["dataset"]["dataset_sha256"],
            "development_queries": report["dataset"]["query_count"],
            "development_chunks": report["dataset"]["corpus_chunk_count"],
            "macro_f1": report["cross_validated_gateway"]["metrics"]["macro_f1"],
            "report_sha256": report["report_sha256"],
            "report_path": str(OUTPUT_PATH.relative_to(ROOT)) if args.write_report else None,
        }
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        return 0
    except (EvaluationError, DecisionGatewayError) as exc:
        print(f"BLOCKED: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
