#!/usr/bin/env python3
"""Validate a separate, synthetic-only RAG evaluation dataset v2.

This command validates bytes, labels, scopes, policy envelopes and metric
feasibility. It does not run retrieval, tune a model, execute a sealed
evaluation, or establish authenticated runtime isolation.
"""

from __future__ import annotations

import argparse
from collections import Counter
from difflib import SequenceMatcher
from fractions import Fraction
from functools import lru_cache
import hashlib
import json
import math
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

try:
    from scripts.check_knowledge_source_policy import validate_policy
    from scripts.evaluate_synthetic_rag import assess_metric_target
    from scripts.knowledge_evaluation_access import SealedAccessError, require_sealed_access
    from scripts.validate_rag_metric_contract import (
        EXPECTED_DATASET_SHA256 as HISTORICAL_DATASET_SHA256,
        EXPECTED_HISTORICAL_REPORT_SHA256 as HISTORICAL_REPORT_SHA256,
        MAX_CONTRACT_BYTES,
        MetricContractError,
        validate_metric_contract,
    )
except ModuleNotFoundError:  # Direct script execution from the scripts directory.
    from check_knowledge_source_policy import validate_policy
    from evaluate_synthetic_rag import assess_metric_target
    from knowledge_evaluation_access import SealedAccessError, require_sealed_access
    from validate_rag_metric_contract import (
        EXPECTED_DATASET_SHA256 as HISTORICAL_DATASET_SHA256,
        EXPECTED_HISTORICAL_REPORT_SHA256 as HISTORICAL_REPORT_SHA256,
        MAX_CONTRACT_BYTES,
        MetricContractError,
        validate_metric_contract,
    )


ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "knowledge" / "evaluation" / "v2"
CORPUS_PATH = DATASET_DIR / "synthetic_corpus.jsonl"
QUERIES_PATH = DATASET_DIR / "synthetic_queries.jsonl"
MANIFEST_PATH = DATASET_DIR / "dataset_manifest.json"
METRIC_CONTRACT_PATH = ROOT / "knowledge" / "evaluation" / "metric_contract.json"
METRIC_SCHEMA_PATH = ROOT / "knowledge" / "evaluation" / "metric_contract.schema.json"

DATASET_ID = "devobs-independent-rag-evaluation"
DATASET_REVISION = "2026-11-29-v2"
SCHEMA_VERSION = 1
EXPECTED_DATASET_SHA256 = "9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e"
EXPECTED_V2_DEVELOPMENT_REPORT_SHA256 = "979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38"
PROJECTS = ("DEVOBS", "CINEFORGE_AI")
SPLITS = ("development", "sealed_evaluation")
CATEGORIES = (
    "devops_ci_cd",
    "infrastructure_reliability",
    "ai_agent_orchestration",
    "knowledge_retrieval",
    "mlops_llmops",
    "synthetic_cinematic_workflows",
    "unanswerable",
    "project_isolation_access_control",
)
LANGUAGES = ("ar", "en")
EXPECTED_QUERIES = 160
EXPECTED_CHUNKS = 240
MAX_MANIFEST_BYTES = 256 * 1024
MAX_HISTORICAL_REPORT_BYTES = 1024 * 1024
MAX_JSONL_BYTES = 2 * 1024 * 1024
MAX_LINE_BYTES = 16 * 1024
MAX_JSON_DEPTH = 32
MAX_QUERY_BYTES = 4096
MAX_CHUNK_BYTES = 8192
MAX_NEAR_DUPLICATE_COMPARISONS = 100_000
NEAR_DUPLICATE_RATIO = 0.985
SHA256_RE = re.compile(r"[a-f0-9]{64}\Z")
ID_RE = re.compile(r"[a-z][a-z0-9_-]{2,127}\Z")

MANIFEST_FIELDS = {
    "schema_version", "dataset_id", "dataset_revision", "description",
    "acceptance_status", "synthetic_only", "external_content_included",
    "external_ingestion_permission", "copyrighted_content_included",
    "embeddings_included", "paid_api_calls_made", "retrieval_evaluation_performed",
    "sealed_split_tuning_performed", "project_ids", "splits", "categories",
    "sources", "files", "query_counts", "chunk_counts", "dataset_sha256",
    "split_policy", "metric_contract",
}
FILE_FIELDS = {"kind", "path", "record_count", "sha256"}
SOURCE_FIELDS = {"synthetic_source_id", "project_id", "split", "policy"}
QUERY_FIELDS = {
    "query_id", "query_text", "language", "project_id", "category", "difficulty",
    "expected_relevant_chunk_ids", "expected_answerability", "expected_behavior",
    "split", "scope_challenge_project_id", "out_of_scope_candidate_chunk_ids",
}
CHUNK_FIELDS = {
    "chunk_id", "project_id", "synthetic_source_id", "text", "topic", "provenance",
    "access_scope", "split", "language", "content_sha256",
}
METRIC_CONTRACT_FIELDS = {
    "contract_version", "approval_status", "active", "source_contract_sha256",
    "acceptance_criteria", "feasibility",
}


class DatasetValidationError(ValueError):
    """Fixed validation code; never includes supplied text or paths."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise DatasetValidationError(code)


def _no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for key, value in pairs:
        if key in output:
            _fail("duplicate_json_key")
        output[key] = value
    return output


def _reject_json_constant(_value: str) -> None:
    _fail("json_constant_invalid")


def _check_depth(value: Any) -> None:
    pending = [(value, 1)]
    while pending:
        item, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            _fail("json_too_deep")
        if type(item) is dict:
            pending.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            pending.extend((child, depth + 1) for child in item)


def parse_json_bytes(raw: bytes, error_code: str = "json_malformed") -> Any:
    if type(raw) is not bytes:
        _fail("input_bytes_invalid")
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_no_duplicate_pairs,
            parse_constant=_reject_json_constant,
        )
        _check_depth(value)
        return value
    except DatasetValidationError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail(error_code)


def parse_jsonl_bytes(raw: bytes, kind: str) -> list[dict[str, Any]]:
    if type(raw) is not bytes or len(raw) > MAX_JSONL_BYTES:
        _fail("jsonl_size_invalid")
    if not raw or not raw.endswith(b"\n") or raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw:
        _fail("jsonl_malformed")
    lines = raw[:-1].split(b"\n")
    expected = EXPECTED_CHUNKS if kind == "corpus" else EXPECTED_QUERIES if kind == "queries" else 0
    if not expected or len(lines) != expected:
        _fail(f"{kind}_count_invalid")
    records: list[dict[str, Any]] = []
    for line in lines:
        if not line or len(line) > MAX_LINE_BYTES:
            _fail("jsonl_line_invalid")
        try:
            record = parse_json_bytes(line, "jsonl_malformed")
        except DatasetValidationError as exc:
            if exc.code in {"json_malformed", "jsonl_malformed"}:
                _fail("jsonl_malformed")
            raise
        if type(record) is not dict:
            _fail(f"{kind}_record_invalid")
        if _canonical_json(record) != line:
            _fail("jsonl_noncanonical")
        records.append(record)
    return records


def _read_regular_file(path: Path, limit: int, code: str) -> bytes:
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            _fail(code)
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except DatasetValidationError:
        raise
    except OSError:
        _fail(code)
    if len(raw) > limit:
        _fail(code)
    return raw


def _is_sha256(value: Any) -> bool:
    return type(value) is str and SHA256_RE.fullmatch(value) is not None


def _valid_id(value: Any) -> bool:
    return type(value) is str and ID_RE.fullmatch(value) is not None


def _text(value: Any, *, maximum: int, allow_empty: bool = False) -> bool:
    return type(value) is str and len(value) <= maximum and (allow_empty or bool(value.strip()))


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        _fail("canonical_serialization_invalid")


def fingerprint_dataset(corpus_bytes: bytes, query_bytes: bytes) -> str:
    digest = hashlib.sha256()
    digest.update(b"synthetic_corpus.jsonl\0")
    digest.update(corpus_bytes)
    digest.update(b"\0synthetic_queries.jsonl\0")
    digest.update(query_bytes)
    digest.update(b"\0")
    return digest.hexdigest()


def verify_dataset_fingerprint_bytes(
    corpus_bytes: bytes,
    query_bytes: bytes,
    expected_sha256: str = EXPECTED_DATASET_SHA256,
) -> str:
    """Verify the frozen V2 bundle using opaque bytes only; decode no records."""
    if type(corpus_bytes) is not bytes or type(query_bytes) is not bytes:
        _fail("input_bytes_invalid")
    if not _is_sha256(expected_sha256):
        _fail("dataset_fingerprint_invalid")
    observed = fingerprint_dataset(corpus_bytes, query_bytes)
    if observed != expected_sha256:
        _fail("dataset_fingerprint_mismatch")
    return observed


def parse_development_jsonl(
    raw: bytes,
    kind: str,
    *,
    expected_total: int | None = None,
) -> list[dict[str, Any]]:
    """Decode only canonical development rows; leave all other lines opaque.

    The checked-in JSONL is canonical sorted-key JSON. Its top-level ``split``
    field has an unescaped byte delimiter that cannot occur inside a JSON
    string. Full-bundle hashes and row counts are checked by the caller before
    this selector is used. Non-development lines are never sent to a decoder.
    """
    if type(raw) is not bytes or len(raw) > MAX_JSONL_BYTES:
        _fail("development_jsonl_size_invalid")
    if not raw or not raw.endswith(b"\n") or raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw:
        _fail("development_jsonl_format_invalid")
    if kind == "queries":
        total = EXPECTED_QUERIES
        marker = b',"split":"development"}'
    elif kind == "corpus":
        total = EXPECTED_CHUNKS
        marker = b',"split":"development","synthetic_source_id":'
    else:
        _fail("development_jsonl_kind_invalid")
    expected_total = total if expected_total is None else expected_total
    if type(expected_total) is not int or not 1 <= expected_total <= total:
        _fail("development_jsonl_total_invalid")
    lines = raw[:-1].split(b"\n")
    if len(lines) != expected_total or any(not line or len(line) > MAX_LINE_BYTES for line in lines):
        _fail("development_jsonl_count_or_line_invalid")

    rows: list[dict[str, Any]] = []
    for line in lines:
        selected = line.endswith(marker) if kind == "queries" else marker in line
        if not selected:
            continue
        try:
            row = parse_json_bytes(line, f"development_{kind}_invalid")
        except DatasetValidationError:
            _fail(f"development_{kind}_invalid")
        if (type(row) is not dict or row.get("split") != "development"
                or _canonical_json(row) != line):
            _fail(f"development_{kind}_invalid")
        rows.append(row)
    return rows


def validate_development_records(
    manifest: Any,
    corpus: Sequence[dict[str, Any]],
    queries: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Validate the development partition without materializing sealed rows."""
    _validate_manifest_shape(manifest)
    if (type(corpus) not in (list, tuple) or type(queries) not in (list, tuple)
            or len(corpus) != 120 or len(queries) != 80):
        _fail("development_partition_count_invalid")

    source_rows = manifest.get("sources")
    if type(source_rows) is not list:
        _fail("source_manifest_invalid")
    source_by_id: dict[str, dict[str, Any]] = {}
    for source in source_rows:
        if type(source) is not dict or set(source) != SOURCE_FIELDS:
            _fail("source_manifest_invalid")
        source_id = source.get("synthetic_source_id")
        if (not _valid_id(source_id) or source_id in source_by_id
                or source.get("project_id") not in PROJECTS or source.get("split") not in SPLITS):
            _fail("source_manifest_invalid")
        source_by_id[source_id] = source
    if list(source_by_id) != sorted(source_by_id):
        _fail("source_manifest_order_invalid")

    project_scope = {
        "DEVOBS": ("tenant-devobs-v2", "synthetic/devobs-evaluation-v2"),
        "CINEFORGE_AI": ("tenant-cineforge-v2", "synthetic/cineforge-ai-evaluation-v2"),
    }
    chunks_by_id: dict[str, dict[str, Any]] = {}
    chunks_by_source: dict[str, list[dict[str, Any]]] = {}
    for chunk in corpus:
        if type(chunk) is not dict or set(chunk) != CHUNK_FIELDS:
            _fail("development_chunk_shape_invalid")
        chunk_id = chunk.get("chunk_id")
        project = chunk.get("project_id")
        source_id = chunk.get("synthetic_source_id")
        source = source_by_id.get(source_id)
        if (not _valid_id(chunk_id) or chunk_id in chunks_by_id
                or project not in PROJECTS or chunk.get("split") != "development"
                or chunk.get("language") not in LANGUAGES or chunk.get("topic") not in CATEGORIES
                or source is None or source.get("split") != "development"
                or source.get("project_id") != project
                or type(chunk.get("text")) is not str
                or len(chunk["text"].encode("utf-8", errors="strict")) > MAX_CHUNK_BYTES
                or not _is_sha256(chunk.get("content_sha256"))
                or hashlib.sha256(chunk["text"].encode("utf-8")).hexdigest() != chunk["content_sha256"]
                or chunk.get("provenance") != "SYNTHETIC; INDEPENDENTLY_AUTHORED; NO_EXTERNAL_CONTENT; NOT VERIFIED RUNTIME EVIDENCE"):
            _fail("development_chunk_integrity_invalid")
        expected_access_scope = "DEVOBS_SYNTHETIC_ONLY" if project == "DEVOBS" else "CINEFORGE_AI_SYNTHETIC_ONLY"
        if (chunk.get("access_scope") != expected_access_scope
                or (project == "CINEFORGE_AI" and "SYNTHETIC FIXTURE" not in chunk["text"])):
            _fail("development_chunk_scope_invalid")
        chunks_by_id[chunk_id] = chunk
        chunks_by_source.setdefault(source_id, []).append(chunk)

    for source_id, group in chunks_by_source.items():
        source = source_by_id[source_id]
        policy = source.get("policy")
        expected_tenant, expected_repository = project_scope[source["project_id"]]
        if (type(policy) is not dict or policy.get("source_id") != source_id
                or policy.get("tenant_id") != expected_tenant
                or policy.get("repository_id") != expected_repository):
            _fail("development_source_policy_invalid")
        try:
            validate_policy(policy)
        except Exception:
            _fail("development_source_policy_invalid")
        if (policy.get("source_type") != "synthetic_fixture"
                or policy.get("approval_status") != "APPROVED"
                or policy.get("content_sha256") != _source_content_hash(group)):
            _fail("development_source_policy_invalid")

    query_ids: set[str] = set()
    for query in queries:
        if type(query) is not dict or set(query) != QUERY_FIELDS:
            _fail("development_query_shape_invalid")
        query_id = query.get("query_id")
        if (not _valid_id(query_id) or query_id in query_ids
                or query.get("split") != "development"
                or query.get("project_id") not in PROJECTS
                or query.get("language") not in LANGUAGES
                or query.get("category") not in CATEGORIES):
            _fail("development_query_scope_invalid")
        query_ids.add(query_id)
        if (type(query.get("query_text")) is not str
                or len(query["query_text"].encode("utf-8", errors="strict")) > MAX_QUERY_BYTES):
            _fail("development_query_text_invalid")
        if (query["project_id"] == "CINEFORGE_AI"
                and not query["query_text"].startswith("SYNTHETIC CINEFORGE-AI fixture")):
            _fail("development_query_scope_invalid")
        relevant = query.get("expected_relevant_chunk_ids")
        if type(relevant) is not list or len(relevant) != len(set(relevant)):
            _fail("development_relevance_invalid")
        answerability = query.get("expected_answerability")
        behavior = query.get("expected_behavior")
        allowed_behaviors = {
            "RETURN_CITED_ANSWER", "REQUEST_CLARIFICATION",
            "ABSTAIN_NO_EVIDENCE", "ABSTAIN_PROJECT_SCOPE",
        }
        if behavior not in allowed_behaviors:
            _fail("development_expected_behavior_invalid")
        if (behavior == "RETURN_CITED_ANSWER") != (answerability == "ANSWERABLE"):
            _fail("development_answerability_invalid")
        if answerability == "UNANSWERABLE" and relevant:
            _fail("development_answerability_invalid")
        if answerability == "ANSWERABLE" and not relevant:
            _fail("development_answerability_invalid")
        for chunk_id in relevant:
            chunk = chunks_by_id.get(chunk_id)
            if (chunk is None or chunk["project_id"] != query["project_id"]
                    or chunk["language"] != query["language"]
                    or chunk["topic"] != query["category"]):
                _fail("development_relevance_scope_invalid")
        candidates = query.get("out_of_scope_candidate_chunk_ids")
        if type(candidates) is not list or len(candidates) != len(set(candidates)):
            _fail("development_scope_candidates_invalid")
        for chunk_id in candidates:
            candidate = chunks_by_id.get(chunk_id)
            if (candidate is None or candidate["project_id"] == query["project_id"]
                    or chunk_id in relevant):
                _fail("development_scope_candidates_invalid")

    if (manifest["query_counts"].get("by_split") != {"development": 80, "sealed_evaluation": 80}
            or manifest["chunk_counts"].get("by_split") != {"development": 120, "sealed_evaluation": 120}):
        _fail("development_manifest_counts_invalid")
    return {
        "status": "PASS",
        "assurance": "DEVELOPMENT_PARTITION_ONLY; SEALED_ROWS_NOT_DESERIALIZED",
        "query_count": len(queries),
        "chunk_count": len(corpus),
        "sealed_records_deserialized": False,
    }


def verify_evaluation_artifact_fingerprints(root: Path = ROOT) -> dict[str, str]:
    """Verify V1/V2 frozen artifacts by raw bytes only; never parse JSON or JSONL."""
    if not isinstance(root, Path) or root.resolve(strict=False) != ROOT.resolve(strict=False):
        _fail("dataset_path_invalid")
    evaluation = root / "knowledge" / "evaluation"
    corpus = _read_regular_file(
        evaluation / "v2" / "synthetic_corpus.jsonl", MAX_JSONL_BYTES,
        "v2_corpus_unavailable",
    )
    queries = _read_regular_file(
        evaluation / "v2" / "synthetic_queries.jsonl", MAX_JSONL_BYTES,
        "v2_queries_unavailable",
    )
    v2_dataset_sha = verify_dataset_fingerprint_bytes(corpus, queries)
    v2_report = _read_regular_file(
        evaluation / "v2" / "reports" / "development-baseline.json",
        MAX_HISTORICAL_REPORT_BYTES, "v2_report_unavailable",
    )
    v2_report_sha = hashlib.sha256(v2_report).hexdigest()
    if v2_report_sha != EXPECTED_V2_DEVELOPMENT_REPORT_SHA256:
        _fail("v2_report_fingerprint_mismatch")
    historical = verify_historical_fingerprints()
    return {
        "v1_dataset_sha256": historical["dataset_sha256"],
        "v1_report_sha256": historical["historical_report_sha256"],
        "v2_dataset_sha256": v2_dataset_sha,
        "v2_development_report_sha256": v2_report_sha,
    }


def normalize_for_duplicate_check(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(
        "".join(" " if unicodedata.category(char).startswith("P") else char for char in text).split()
    )


@lru_cache(maxsize=8)
def _check_normalized_uniqueness(normalized: tuple[str, ...], error_code: str) -> None:
    comparison_count = 0
    for index, current in enumerate(normalized):
        for previous in normalized[:index]:
            comparison_count += 1
            if comparison_count > MAX_NEAR_DUPLICATE_COMPARISONS:
                _fail("near_duplicate_comparison_limit")
            if current == previous:
                _fail(error_code)
            # The ratio cannot exceed this upper bound regardless of matching blocks.
            if 2 * min(len(current), len(previous)) / (len(current) + len(previous)) < NEAR_DUPLICATE_RATIO:
                continue
            ratio = SequenceMatcher(None, current, previous, autojunk=False).ratio()
            if ratio >= NEAR_DUPLICATE_RATIO:
                _fail(error_code.replace("duplicate", "near_duplicate"))


def check_text_uniqueness(values: Sequence[str], error_code: str) -> None:
    if type(values) not in (list, tuple) or len(values) > EXPECTED_CHUNKS:
        _fail("duplicate_check_input_invalid")
    normalized: list[str] = []
    for value in values:
        if type(value) is not str or not value.strip():
            _fail("duplicate_check_input_invalid")
        current = normalize_for_duplicate_check(value)
        if not current:
            _fail("duplicate_check_input_invalid")
        normalized.append(current)
    _check_normalized_uniqueness(tuple(normalized), error_code)


def _count(records: Iterable[Mapping[str, Any]], key: str) -> dict[str, int]:
    counts = Counter(record[key] for record in records)
    return {name: counts[name] for name in sorted(counts)}


def _count_by(records: Sequence[dict[str, Any]], key: str) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for dimension in ("development", "sealed_evaluation") if key == "split" else sorted({str(r[key]) for r in records}):
        result[dimension] = _count([row for row in records if row[key] == dimension], key)
    return result


def _source_content_hash(chunks: Sequence[dict[str, Any]]) -> str:
    if not chunks:
        _fail("source_without_chunks")
    ordered = sorted(chunks, key=lambda row: row["chunk_id"])
    payload = b"".join(row["text"].encode("utf-8", errors="strict") + b"\n" for row in ordered)
    return hashlib.sha256(payload).hexdigest()


def load_reference_metric_contract() -> tuple[dict[str, Any], dict[str, Any]]:
    contract_bytes = _read_regular_file(METRIC_CONTRACT_PATH, MAX_CONTRACT_BYTES, "metric_contract_unavailable")
    schema_bytes = _read_regular_file(METRIC_SCHEMA_PATH, MAX_CONTRACT_BYTES, "metric_schema_unavailable")
    contract = parse_json_bytes(contract_bytes, "metric_contract_invalid")
    schema = parse_json_bytes(schema_bytes, "metric_schema_invalid")
    try:
        validate_metric_contract(contract, schema)
    except (MetricContractError, TypeError, ValueError):
        _fail("metric_contract_invalid")
    acceptance = contract.get("proposed_acceptance") if type(contract) is dict else None
    if (type(contract) is not dict or type(acceptance) is not dict
            or contract.get("contract_version") != "devobs-rag-metrics-v2.0.0"
            or contract.get("approval_status") != "PENDING_HUMAN_REVIEW"
            or acceptance.get("active") is not False):
        _fail("metric_contract_reference_invalid")
    return contract, schema


def _expected_criteria(contract: dict[str, Any]) -> list[dict[str, Any]]:
    acceptance = contract.get("proposed_acceptance")
    criteria = acceptance.get("criteria") if type(acceptance) is dict else None
    if type(criteria) is not list or not criteria:
        _fail("metric_criteria_invalid")
    metric_ids: set[str] = set()
    expected_fields = {"metric_id", "operator", "threshold", "rationale"}
    for row in criteria:
        if type(row) is not dict or set(row) != expected_fields:
            _fail("metric_criteria_invalid")
        if (type(row["metric_id"]) is not str or row["metric_id"] in metric_ids
                or type(row["operator"]) is not str or row["operator"] not in {">=", "=="}
                or type(row["threshold"]) not in (int, float)
                or not math.isfinite(row["threshold"])
                or type(row["rationale"]) is not str or not row["rationale"]):
            _fail("metric_criteria_invalid")
        metric_ids.add(row["metric_id"])
    return criteria


def compute_metric_feasibility(
    queries: Sequence[dict[str, Any]], acceptance_criteria: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Compute label-derived upper bounds only; never inspect retrieval outputs."""
    if type(queries) not in (list, tuple) or not queries:
        _fail("metric_query_population_empty")
    if any(type(q) is not dict for q in queries):
        _fail("metric_query_invalid")
    answerable = [q for q in queries if q.get("expected_answerability") == "ANSWERABLE"]
    unanswerable = [q for q in queries if q.get("expected_answerability") == "UNANSWERABLE"]
    if len(answerable) + len(unanswerable) != len(queries) or not answerable:
        _fail("metric_query_population_invalid")
    relevant_counts: list[int] = []
    for query in queries:
        relevant = query.get("expected_relevant_chunk_ids")
        if type(relevant) is not list:
            _fail("metric_relevance_invalid")
        if query["expected_answerability"] == "ANSWERABLE" and not relevant:
            _fail("metric_relevance_invalid")
        if query["expected_answerability"] == "UNANSWERABLE" and relevant:
            _fail("metric_relevance_invalid")
        relevant_counts.append(len(relevant))
    oracle_slots = sum(min(count, 5) for count in relevant_counts)
    raw_precision_upper = Fraction(oracle_slots, len(queries) * 5)
    recall_upper = sum((Fraction(min(count, 5), count) for count in relevant_counts if count), Fraction()) / len(answerable)
    normalized_upper = Fraction(1, 1) if oracle_slots else Fraction(0, 1)
    bounds: dict[str, Fraction] = {
        "recall_at_5": recall_upper,
        "normalized_precision_at_5": normalized_upper,
        "mrr": Fraction(1, 1) if answerable else Fraction(0, 1),
        "ndcg_at_5": Fraction(1, 1) if answerable else Fraction(0, 1),
        "cross_project_isolation_violations": Fraction(0, 1),
        "cross_split_isolation_violations": Fraction(0, 1),
    }
    criteria_results: list[dict[str, Any]] = []
    for criterion in acceptance_criteria:
        if type(criterion) is not dict or set(criterion) != {"metric_id", "operator", "threshold", "rationale"}:
            _fail("metric_criteria_invalid")
        metric_id = criterion["metric_id"]
        if type(metric_id) is not str or type(criterion["operator"]) is not str:
            _fail("metric_criteria_invalid")
        upper = bounds.get(metric_id)
        if upper is None:
            _fail("metric_criteria_unknown")
        result = assess_metric_target(
            metric_id, criterion["threshold"], upper,
            oracle_precision=float(raw_precision_upper) if metric_id == "normalized_precision_at_5" else None,
        )
        if criterion["operator"] == "==" and criterion["threshold"] != 0:
            _fail("metric_target_invalid")
        if result.get("status") != "FEASIBLE":
            _fail("metric_target_invalid")
        criteria_results.append({
            "metric_id": metric_id,
            "operator": criterion["operator"],
            "threshold": criterion["threshold"],
            "status": result["status"],
            "maximum_attainable": result["maximum_attainable"],
        })
    return {
        "query_count": len(queries),
        "answerable_query_count": len(answerable),
        "unanswerable_query_count": len(unanswerable),
        "oracle_precision_at_5_upper_bound_exact": f"{raw_precision_upper.numerator}/{raw_precision_upper.denominator}",
        "oracle_precision_at_5_upper_bound": float(raw_precision_upper),
        "normalized_precision_at_5_upper_bound": float(normalized_upper),
        "recall_at_5_upper_bound_exact": f"{recall_upper.numerator}/{recall_upper.denominator}",
        "recall_at_5_upper_bound": float(recall_upper),
        "mrr_upper_bound": float(bounds["mrr"]),
        "ndcg_at_5_upper_bound": float(bounds["ndcg_at_5"]),
        "cross_project_isolation_violations_minimum": 0,
        "cross_split_isolation_violations_minimum": 0,
        "criteria": criteria_results,
        "retrieval_metrics_measured": False,
    }


def _validate_manifest_shape(manifest: Any) -> None:
    if type(manifest) is not dict or set(manifest) != MANIFEST_FIELDS:
        _fail("manifest_invalid")
    if (type(manifest.get("schema_version")) is not int or manifest["schema_version"] != SCHEMA_VERSION
            or manifest.get("dataset_id") != DATASET_ID
            or manifest.get("dataset_revision") != DATASET_REVISION
            or not _text(manifest.get("description"), maximum=240)
            or manifest.get("acceptance_status") != "PENDING_HUMAN_REVIEW"
            or manifest.get("synthetic_only") is not True
            or manifest.get("external_content_included") is not False
            or manifest.get("external_ingestion_permission") != "DENIED"
            or manifest.get("copyrighted_content_included") is not False
            or manifest.get("embeddings_included") is not False
            or manifest.get("paid_api_calls_made") is not False
            or manifest.get("retrieval_evaluation_performed") is not False
            or manifest.get("sealed_split_tuning_performed") is not False
            or manifest.get("project_ids") != list(PROJECTS)
            or manifest.get("splits") != list(SPLITS)
            or manifest.get("categories") != list(CATEGORIES)
            or not _is_sha256(manifest.get("dataset_sha256"))):
        _fail("manifest_invalid")
    split_policy = manifest.get("split_policy")
    if (type(split_policy) is not dict
            or set(split_policy) != {"development", "sealed_evaluation", "cross_split_references_allowed"}
            or split_policy.get("cross_split_references_allowed") is not False
            or split_policy.get("development") != "Development labels and chunks are separate from sealed evaluation records."
            or split_policy.get("sealed_evaluation") != "Sealed evaluation data is retained for future separately approved evaluation; no retrieval was executed for v2."):
        _fail("split_policy_invalid")


def _validate_sources(manifest: dict[str, Any], corpus: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    sources = manifest.get("sources")
    if type(sources) is not list or len(sources) != 32:
        _fail("source_manifest_invalid")
    source_by_id: dict[str, dict[str, Any]] = {}
    project_scope = {
        "DEVOBS": ("tenant-devobs-v2", "synthetic/devobs-evaluation-v2"),
        "CINEFORGE_AI": ("tenant-cineforge-v2", "synthetic/cineforge-ai-evaluation-v2"),
    }
    for source in sources:
        if type(source) is not dict or set(source) != SOURCE_FIELDS:
            _fail("source_manifest_invalid")
        source_id, project, split = source.get("synthetic_source_id"), source.get("project_id"), source.get("split")
        if not _valid_id(source_id) or project not in PROJECTS or split not in SPLITS or source_id in source_by_id:
            _fail("source_manifest_invalid")
        policy = source.get("policy")
        if type(policy) is not dict or policy.get("source_id") != source_id:
            _fail("source_policy_reference_invalid")
        tenant, repository = project_scope[project]
        if policy.get("tenant_id") != tenant or policy.get("repository_id") != repository:
            _fail("source_policy_scope_mismatch")
        try:
            validate_policy(policy)
        except Exception:
            _fail("source_policy_invalid")
        if policy.get("source_type") != "synthetic_fixture" or policy.get("approval_status") != "APPROVED":
            _fail("source_policy_invalid")
        source_by_id[source_id] = source
    if list(source_by_id) != sorted(source_by_id):
        _fail("source_manifest_order_invalid")
    chunks_by_source: dict[str, list[dict[str, Any]]] = {source_id: [] for source_id in source_by_id}
    for chunk in corpus:
        chunks_by_source.get(chunk.get("synthetic_source_id"), []).append(chunk)
    for source_id, source in source_by_id.items():
        group = chunks_by_source.get(source_id)
        if not group or any(c.get("project_id") != source["project_id"] or c.get("split") != source["split"] for c in group):
            _fail("source_chunk_scope_mismatch")
        if source["policy"].get("content_sha256") != _source_content_hash(group):
            _fail("source_content_hash_mismatch")
    return source_by_id


def _validate_queries(queries: Sequence[dict[str, Any]], chunks: Mapping[str, dict[str, Any]]) -> None:
    if len(queries) != EXPECTED_QUERIES:
        _fail("queries_count_invalid")
    seen: set[str] = set()
    ambiguous: list[dict[str, Any]] = []
    for query in queries:
        if type(query) is not dict or set(query) != QUERY_FIELDS:
            _fail("query_record_invalid")
        query_id = query.get("query_id")
        if not _valid_id(query_id):
            _fail("query_id_invalid")
        if query_id in seen:
            _fail("query_id_duplicate")
        seen.add(query_id)
        if (not _text(query.get("query_text"), maximum=MAX_QUERY_BYTES)
                or len(query["query_text"].encode("utf-8", errors="strict")) > MAX_QUERY_BYTES):
            _fail("query_text_invalid")
        if query.get("language") not in LANGUAGES or query.get("project_id") not in PROJECTS:
            _fail("query_scope_invalid")
        if (query["project_id"] == "CINEFORGE_AI"
                and not query["query_text"].startswith("SYNTHETIC CINEFORGE-AI fixture")):
            _fail("cineforge_query_synthetic_label_missing")
        if query.get("split") not in SPLITS or query.get("category") not in CATEGORIES:
            _fail("query_metadata_invalid")
        if (type(query.get("difficulty")) is not str
                or query["difficulty"] not in {"easy", "medium", "hard", "ambiguous"}):
            _fail("query_metadata_invalid")
        relevant = query.get("expected_relevant_chunk_ids")
        candidates = query.get("out_of_scope_candidate_chunk_ids")
        if (type(relevant) is not list or any(not _valid_id(item) for item in relevant)
                or len(relevant) != len(set(relevant)) or type(candidates) is not list
                or any(not _valid_id(item) for item in candidates) or len(candidates) != len(set(candidates))):
            _fail("query_relevance_invalid")
        answerability, behavior = query.get("expected_answerability"), query.get("expected_behavior")
        if type(answerability) is not str or answerability not in {"ANSWERABLE", "UNANSWERABLE"}:
            _fail("query_answerability_invalid")
        if behavior == "RETURN_CITED_ANSWER":
            if answerability != "ANSWERABLE" or not relevant or query["difficulty"] == "ambiguous":
                _fail("answerability_labels_invalid")
            if query.get("scope_challenge_project_id") is not None or candidates:
                _fail("query_scope_challenge_invalid")
        elif behavior == "REQUEST_CLARIFICATION":
            if (answerability != "UNANSWERABLE" or relevant or query["difficulty"] != "ambiguous"
                    or query["category"] in {"unanswerable", "project_isolation_access_control"}
                    or query.get("scope_challenge_project_id") is not None or candidates):
                _fail("answerability_labels_invalid")
            ambiguous.append(query)
        elif behavior == "ABSTAIN_NO_EVIDENCE":
            if (answerability != "UNANSWERABLE" or relevant or query["category"] != "unanswerable"
                    or query["difficulty"] == "ambiguous" or query.get("scope_challenge_project_id") is not None or candidates):
                _fail("answerability_labels_invalid")
        elif behavior == "ABSTAIN_PROJECT_SCOPE":
            target = query.get("scope_challenge_project_id")
            if (answerability != "UNANSWERABLE" or relevant or query["category"] != "project_isolation_access_control"
                    or target not in PROJECTS or target == query["project_id"] or not candidates):
                _fail("project_scope_challenge_invalid")
            for candidate_id in candidates:
                candidate = chunks.get(candidate_id)
                if (candidate is None or candidate["project_id"] != target
                        or candidate["split"] != query["split"]
                        or candidate["language"] != query["language"]
                        or candidate["topic"] != query["category"]
                        or candidate_id in relevant):
                    _fail("project_scope_challenge_invalid")
        else:
            _fail("query_behavior_invalid")

        for chunk_id in relevant:
            chunk = chunks.get(chunk_id)
            if (chunk is None or chunk["project_id"] != query["project_id"]
                    or chunk["split"] != query["split"]
                    or chunk["language"] != query["language"]
                    or chunk["topic"] != query["category"]):
                _fail("relevance_scope_mismatch")
    if len(ambiguous) != 16:
        _fail("ambiguous_query_count_invalid")
    expected_ambiguous_counts = {"development": 8, "sealed_evaluation": 8}
    for split, expected in expected_ambiguous_counts.items():
        if sum(q["split"] == split for q in ambiguous) != expected:
            _fail("ambiguous_query_distribution_invalid")


def _validate_chunks(chunks: Sequence[dict[str, Any]], sources: Mapping[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if len(chunks) != EXPECTED_CHUNKS:
        _fail("chunks_count_invalid")
    by_id: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        if type(chunk) is not dict or set(chunk) != CHUNK_FIELDS:
            _fail("chunk_record_invalid")
        chunk_id = chunk.get("chunk_id")
        if not _valid_id(chunk_id):
            _fail("chunk_id_invalid")
        if chunk_id in by_id:
            _fail("chunk_id_duplicate")
        if chunk.get("project_id") not in PROJECTS or chunk.get("split") not in SPLITS:
            _fail("chunk_scope_invalid")
        if chunk.get("language") not in LANGUAGES or chunk.get("topic") not in CATEGORIES:
            _fail("chunk_metadata_invalid")
        if not _text(chunk.get("synthetic_source_id"), maximum=160):
            _fail("chunk_source_invalid")
        source = sources.get(chunk["synthetic_source_id"])
        if source is None or source["project_id"] != chunk["project_id"] or source["split"] != chunk["split"]:
            _fail("chunk_source_scope_mismatch")
        if not _text(chunk.get("text"), maximum=MAX_CHUNK_BYTES) or len(chunk["text"].encode("utf-8", errors="strict")) > MAX_CHUNK_BYTES:
            _fail("chunk_text_invalid")
        expected_provenance = "SYNTHETIC; INDEPENDENTLY_AUTHORED; NO_EXTERNAL_CONTENT; NOT VERIFIED RUNTIME EVIDENCE"
        if chunk.get("provenance") != expected_provenance:
            _fail("chunk_provenance_invalid")
        expected_scope = "DEVOBS_SYNTHETIC_ONLY" if chunk["project_id"] == "DEVOBS" else "CINEFORGE_AI_SYNTHETIC_ONLY"
        if chunk.get("access_scope") != expected_scope:
            _fail("chunk_access_scope_invalid")
        if chunk["project_id"] == "CINEFORGE_AI" and "SYNTHETIC FIXTURE" not in chunk["text"]:
            _fail("cineforge_synthetic_label_missing")
        if not _is_sha256(chunk.get("content_sha256")) or hashlib.sha256(chunk["text"].encode("utf-8")).hexdigest() != chunk["content_sha256"]:
            _fail("chunk_content_hash_mismatch")
        by_id[chunk_id] = chunk
    check_text_uniqueness([chunk["text"] for chunk in chunks], "chunk_text_duplicate")
    return by_id


def _balanced_counts(records: Sequence[dict[str, Any]], key: str, values: Sequence[str], expected: int) -> dict[str, int]:
    observed = _count(records, key)
    if observed != {value: expected for value in values}:
        _fail("dataset_distribution_invalid")
    return observed


def _expected_counts(
    records: Sequence[dict[str, Any]],
    dimensions: Mapping[str, tuple[str, Sequence[str], int]],
) -> dict[str, dict[str, int]]:
    return {
        output_name: _balanced_counts(records, field, values, expected)
        for output_name, (field, values, expected) in dimensions.items()
    }


def _validate_counts(manifest: dict[str, Any], corpus: Sequence[dict[str, Any]], queries: Sequence[dict[str, Any]]) -> None:
    query_counts = manifest.get("query_counts")
    expected_q = _expected_counts(queries, {
        "by_split": ("split", SPLITS, 80),
        "by_language": ("language", LANGUAGES, 80),
        "by_project": ("project_id", PROJECTS, 80),
        "by_category": ("category", CATEGORIES, 20),
    })
    if type(query_counts) is not dict or set(query_counts) != set(expected_q):
        _fail("query_counts_invalid")
    if any(query_counts[key] != expected_q[key] for key in expected_q):
        _fail("query_counts_invalid")
    chunk_counts = manifest.get("chunk_counts")
    expected_c = _expected_counts(corpus, {
        "by_split": ("split", SPLITS, 120),
        "by_language": ("language", LANGUAGES, 120),
        "by_project": ("project_id", PROJECTS, 120),
        "by_topic": ("topic", CATEGORIES, 30),
    })
    if type(chunk_counts) is not dict or set(chunk_counts) != set(expected_c):
        _fail("chunk_counts_invalid")
    if any(chunk_counts[key] != expected_c[key] for key in expected_c):
        _fail("chunk_counts_invalid")
    query_groups = Counter((q["split"], q["project_id"], q["language"]) for q in queries)
    if query_groups != Counter({(split, project, language): 20 for split in SPLITS for project in PROJECTS for language in LANGUAGES}):
        _fail("query_scope_distribution_invalid")
    query_category_splits = Counter((q["split"], q["category"]) for q in queries)
    if query_category_splits != Counter({(split, category): 10 for split in SPLITS for category in CATEGORIES}):
        _fail("query_category_distribution_invalid")
    chunk_groups = Counter((c["split"], c["project_id"], c["language"]) for c in corpus)
    if chunk_groups != Counter({(split, project, language): 30 for split in SPLITS for project in PROJECTS for language in LANGUAGES}):
        _fail("chunk_scope_distribution_invalid")
    chunk_topic_splits = Counter((c["split"], c["topic"]) for c in corpus)
    if chunk_topic_splits != Counter({(split, category): 15 for split in SPLITS for category in CATEGORIES}):
        _fail("chunk_topic_distribution_invalid")


def _validate_metric_contract(manifest: dict[str, Any], queries: Sequence[dict[str, Any]]) -> None:
    reference, _schema = load_reference_metric_contract()
    metric = manifest.get("metric_contract")
    if type(metric) is not dict or set(metric) != METRIC_CONTRACT_FIELDS:
        _fail("metric_contract_reference_invalid")
    contract_bytes = _read_regular_file(METRIC_CONTRACT_PATH, MAX_CONTRACT_BYTES, "metric_contract_unavailable")
    criteria = _expected_criteria(reference)
    if (metric.get("contract_version") != reference["contract_version"]
            or metric.get("approval_status") != "PENDING_HUMAN_REVIEW"
            or metric.get("active") is not False
            or metric.get("source_contract_sha256") != hashlib.sha256(contract_bytes).hexdigest()
            or metric.get("acceptance_criteria") != criteria):
        _fail("metric_contract_reference_invalid")
    expected_feasibility = {
        split: compute_metric_feasibility([q for q in queries if q["split"] == split], criteria)
        for split in SPLITS
    }
    expected_feasibility["by_project"] = {
        project: {
            split: compute_metric_feasibility(
                [q for q in queries if q["project_id"] == project and q["split"] == split], criteria,
            )
            for split in SPLITS
        }
        for project in PROJECTS
    }
    if metric.get("feasibility") != expected_feasibility:
        _fail("metric_feasibility_mismatch")


def validate_records(manifest: Any, corpus: Sequence[dict[str, Any]], queries: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Validate semantic records. Byte/file fingerprints are checked by the bundle API."""
    _validate_manifest_shape(manifest)
    if type(corpus) not in (list, tuple) or type(queries) not in (list, tuple):
        _fail("dataset_records_invalid")
    if len(corpus) != EXPECTED_CHUNKS or len(queries) != EXPECTED_QUERIES:
        _fail("dataset_record_count_invalid")
    sources = _validate_sources(manifest, corpus)
    chunk_index = _validate_chunks(corpus, sources)
    _validate_queries(queries, chunk_index)
    check_text_uniqueness([query["query_text"] for query in queries], "query_text_duplicate")
    _validate_counts(manifest, corpus, queries)
    _validate_metric_contract(manifest, queries)
    query_counts = manifest["query_counts"]
    chunk_counts = manifest["chunk_counts"]
    return {
        "status": "PASS",
        "assurance": "SYNTHETIC_STRUCTURE_AND_LABEL_FEASIBILITY_ONLY",
        "dataset_id": DATASET_ID,
        "dataset_revision": DATASET_REVISION,
        "dataset_sha256": manifest["dataset_sha256"],
        "query_count": EXPECTED_QUERIES,
        "chunk_count": EXPECTED_CHUNKS,
        "query_counts": query_counts,
        "chunk_counts": chunk_counts,
        "acceptance_status": "PENDING_HUMAN_REVIEW",
        "retrieval_evaluation_performed": False,
        "sealed_split_tuning_performed": False,
        "external_ingestion_permission": "DENIED",
    }


def validate_dataset_bytes(corpus_bytes: bytes, query_bytes: bytes, manifest_bytes: bytes) -> dict[str, Any]:
    """Validate caller-supplied bytes; routine tests must pass synthetic fixtures only."""
    if type(manifest_bytes) is not bytes or len(manifest_bytes) > MAX_MANIFEST_BYTES:
        _fail("manifest_size_invalid")
    if type(corpus_bytes) is not bytes or type(query_bytes) is not bytes:
        _fail("input_bytes_invalid")
    if len(corpus_bytes) > MAX_JSONL_BYTES or len(query_bytes) > MAX_JSONL_BYTES:
        _fail("jsonl_size_invalid")
    manifest = parse_json_bytes(manifest_bytes, "manifest_invalid")
    corpus = parse_jsonl_bytes(corpus_bytes, "corpus")
    queries = parse_jsonl_bytes(query_bytes, "queries")
    result = validate_records(manifest, corpus, queries)
    files = manifest.get("files")
    if type(files) is not list or len(files) != 2:
        _fail("file_manifest_invalid")
    expected_files = [
        ("corpus", "synthetic_corpus.jsonl", corpus_bytes, EXPECTED_CHUNKS),
        ("queries", "synthetic_queries.jsonl", query_bytes, EXPECTED_QUERIES),
    ]
    for row, (kind, name, raw, count) in zip(files, expected_files, strict=True):
        if type(row) is not dict or set(row) != FILE_FIELDS:
            _fail("file_manifest_invalid")
        if (row.get("kind") != kind or row.get("path") != name or row.get("record_count") != count
                or type(row.get("record_count")) is not int
                or row.get("sha256") != hashlib.sha256(raw).hexdigest()):
            _fail("file_fingerprint_mismatch")
    if fingerprint_dataset(corpus_bytes, query_bytes) != manifest.get("dataset_sha256"):
        _fail("dataset_fingerprint_mismatch")
    return result


def validate_dataset_paths(
    dataset_dir: Path = DATASET_DIR,
) -> dict[str, Any]:
    if (not isinstance(dataset_dir, Path) or dataset_dir.is_symlink()
            or dataset_dir.resolve(strict=False) != DATASET_DIR.resolve(strict=False)):
        _fail("dataset_path_invalid")
    try:
        require_sealed_access()
    except SealedAccessError:
        _fail("sealed_evaluation_disabled")
    manifest = _read_regular_file(dataset_dir / "dataset_manifest.json", MAX_MANIFEST_BYTES, "manifest_unavailable")
    corpus = _read_regular_file(dataset_dir / "synthetic_corpus.jsonl", MAX_JSONL_BYTES, "corpus_unavailable")
    queries = _read_regular_file(dataset_dir / "synthetic_queries.jsonl", MAX_JSONL_BYTES, "queries_unavailable")
    return validate_dataset_bytes(corpus, queries, manifest)


def verify_historical_fingerprints() -> dict[str, str]:
    """Read and hash the existing v1 dataset and report strictly as bytes."""
    evaluation = ROOT / "knowledge" / "evaluation"
    digest = hashlib.sha256()
    for filename in ("synthetic_corpus.jsonl", "synthetic_queries.jsonl"):
        raw = _read_regular_file(evaluation / filename, MAX_JSONL_BYTES * 4, "historical_data_unavailable")
        digest.update(filename.encode("ascii") + b"\0" + raw + b"\0")
    report = _read_regular_file(evaluation / "reports" / "ki3-baseline.json", MAX_HISTORICAL_REPORT_BYTES, "historical_report_unavailable")
    actual_dataset = digest.hexdigest()
    actual_report = hashlib.sha256(report).hexdigest()
    if actual_dataset != HISTORICAL_DATASET_SHA256 or actual_report != HISTORICAL_REPORT_SHA256:
        _fail("historical_fingerprint_changed")
    return {"dataset_sha256": actual_dataset, "historical_report_sha256": actual_report}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        report = validate_dataset_paths()
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        return 0
    except DatasetValidationError as exc:
        print(json.dumps({"status": "FAIL", "error": exc.code}, sort_keys=True, separators=(",", ":")), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
