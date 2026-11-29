#!/usr/bin/env python3
"""Validate Devobs' local synthetic retrieval-evaluation dataset.

This validator is deterministic and offline. It validates dataset structure,
project/split references and integrity hashes; it does not run retrieval or
establish runtime authorization, source authenticity, or production quality.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "knowledge" / "evaluation"
DEFAULT_CORPUS = DEFAULT_DIR / "synthetic_corpus.jsonl"
DEFAULT_QUERIES = DEFAULT_DIR / "synthetic_queries.jsonl"
DEFAULT_MANIFEST = DEFAULT_DIR / "dataset_manifest.json"
MAX_MANIFEST_BYTES = 64 * 1024
MAX_JSONL_BYTES = 8 * 1024 * 1024
MAX_LINE_BYTES = 16 * 1024
MAX_JSON_DEPTH = 32
MAX_QUERIES = 2_000
MAX_CHUNKS = 2_000
MAX_QUERY_BYTES = 4_096
MAX_CHUNK_BYTES = 8_192
PROJECTS = ("DEVOBS", "CINEFORGE_AI")
SPLITS = ("development", "evaluation")
CATEGORIES = (
    "ai_agent_orchestration",
    "devops_ci_cd",
    "infrastructure_reliability",
    "knowledge_retrieval",
    "mlops_llmops",
    "project_isolation_access_control",
    "synthetic_cinematic_workflows",
    "unanswerable",
)
CHUNK_TOPICS = (
    "ai_agent_orchestration",
    "devops_ci_cd",
    "infrastructure_reliability",
    "knowledge_retrieval",
    "mlops_llmops",
    "project_scope_scenario",
    "synthetic_cinematic_workflows",
    "unanswerable_decoy",
)
METRIC_CONTRACT = (
    "Recall@1", "Recall@3", "Recall@5", "Precision@1", "Precision@3",
    "Precision@5", "MRR", "nDCG@5", "citation_accuracy",
    "unanswerable_query_handling", "cross_project_isolation_violations",
)
QUERY_FIELDS = {
    "query_id", "query_text", "language", "project_id", "category", "difficulty",
    "expected_relevant_chunk_ids", "expected_answerability", "expected_behavior",
    "split", "scope_challenge_project_id", "out_of_scope_candidate_chunk_ids",
}
CHUNK_FIELDS = {
    "chunk_id", "project_id", "synthetic_source_id", "text", "topic", "provenance",
    "access_scope", "split", "content_sha256",
}
SOURCE_FIELDS = {"synthetic_source_id", "project_id", "provenance"}
SOURCE_PROVENANCE_FIELDS = {
    "synthetic", "authorship", "origin", "external_content_included", "domain",
}
CHUNK_PROVENANCE_FIELDS = {
    "synthetic", "authorship", "origin", "split", "contains_external_content",
}
MANIFEST_FIELDS = {
    "schema_version", "dataset_id", "dataset_revision", "description", "synthetic_only",
    "external_content_included", "external_ingestion_permission", "copyrighted_content_included",
    "embeddings_included", "paid_api_calls_made", "project_ids", "categories", "sources",
    "files", "query_counts", "chunk_counts", "dataset_sha256", "split_policy", "metric_contract",
}
FILE_FIELDS = {"kind", "path", "record_count", "sha256"}
_HEX_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_SOURCE_ID = re.compile(r"^synthetic-[a-z0-9-]{3,80}$")
_RECORD_ID = re.compile(r"^(?:query|chunk)-[a-z0-9][a-z0-9_-]{1,110}$")


class DatasetValidationError(ValueError):
    """A sanitized, stable validation error identified only by its code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise DatasetValidationError(code)


def _no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail("duplicate_json_key")
        result[key] = value
    return result


def _parse_constant(_value: str) -> None:
    _fail("json_constant_invalid")


def _check_depth(value: Any) -> None:
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            _fail("json_too_deep")
        if type(current) is dict:
            stack.extend((item, depth + 1) for item in current.values())
        elif type(current) is list:
            stack.extend((item, depth + 1) for item in current)


def _loads(raw: bytes) -> Any:
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_no_duplicate_pairs,
            parse_constant=_parse_constant,
        )
        _check_depth(value)
        return value
    except DatasetValidationError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail("json_malformed")


def _parse_jsonl(raw: bytes, *, kind: str, max_records: int) -> list[dict[str, Any]]:
    if type(raw) is not bytes or len(raw) > MAX_JSONL_BYTES:
        _fail("jsonl_size_invalid")
    if not raw or not raw.endswith(b"\n") or raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw:
        _fail("jsonl_malformed")
    lines = raw[:-1].split(b"\n")
    if not lines or len(lines) > max_records:
        _fail(f"{kind}_count_invalid")
    records: list[dict[str, Any]] = []
    for line in lines:
        if not line or len(line) > MAX_LINE_BYTES:
            _fail("jsonl_line_invalid")
        try:
            value = _loads(line)
        except DatasetValidationError as exc:
            if exc.code == "json_malformed":
                _fail("jsonl_malformed")
            raise
        if type(value) is not dict:
            _fail(f"{kind}_record_invalid")
        records.append(value)
    return records


def _is_string(value: Any, *, maximum: int = 512, allow_empty: bool = False) -> bool:
    return type(value) is str and (allow_empty or bool(value.strip())) and len(value) <= maximum


def _is_sha256(value: Any) -> bool:
    return type(value) is str and _HEX_SHA256.fullmatch(value) is not None


def _utf8_size(value: str) -> int:
    try:
        return len(value.encode("utf-8", errors="strict"))
    except UnicodeError:
        _fail("text_encoding_invalid")


def _normalized_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    output: list[str] = []
    for char in text:
        if char.isspace() or unicodedata.category(char).startswith("P"):
            output.append(" ")
        else:
            output.append(char)
    return " ".join("".join(output).split())


def _valid_project(value: Any) -> bool:
    return type(value) is str and value in PROJECTS


def _validate_manifest(manifest: Any) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    if type(manifest) is not dict or set(manifest) != MANIFEST_FIELDS:
        _fail("manifest_invalid")
    if (manifest.get("schema_version") != 1 or type(manifest.get("schema_version")) is not int
            or manifest.get("dataset_id") != "devobs-synthetic-rag-evaluation"
            or manifest.get("dataset_revision") != "2026-11-28-v1"
            or not _is_string(manifest.get("description"), maximum=240)
            or manifest.get("synthetic_only") is not True
            or manifest.get("external_content_included") is not False
            or manifest.get("external_ingestion_permission") != "DENIED"
            or manifest.get("copyrighted_content_included") is not False
            or manifest.get("embeddings_included") is not False
            or manifest.get("paid_api_calls_made") is not False
            or manifest.get("project_ids") != list(PROJECTS)
            or manifest.get("categories") != list(CATEGORIES)):
        _fail("manifest_invalid")
    if not _is_sha256(manifest.get("dataset_sha256")):
        _fail("manifest_invalid")

    sources = manifest.get("sources")
    if type(sources) is not list or len(sources) != 10:
        _fail("source_manifest_invalid")
    source_by_id: dict[str, dict[str, Any]] = {}
    source_ids: list[str] = []
    for source in sources:
        if type(source) is not dict or set(source) != SOURCE_FIELDS:
            _fail("source_manifest_invalid")
        source_id = source.get("synthetic_source_id")
        project = source.get("project_id")
        provenance = source.get("provenance")
        if (type(source_id) is not str or not _SOURCE_ID.fullmatch(source_id)
                or not _valid_project(project) or type(provenance) is not dict
                or set(provenance) != SOURCE_PROVENANCE_FIELDS
                or provenance.get("synthetic") is not True
                or provenance.get("authorship") != "INDEPENDENTLY_AUTHORED"
                or provenance.get("origin") != "CREATED_FOR_DEVOBS_RAG_EVALUATION"
                or provenance.get("external_content_included") is not False
                or not _is_string(provenance.get("domain"), maximum=80)):
            _fail("source_manifest_invalid")
        if source_id in source_by_id:
            _fail("source_id_duplicate")
        source_by_id[source_id] = source
        source_ids.append(source_id)
    if source_ids != sorted(source_ids):
        _fail("source_manifest_order_invalid")

    files = manifest.get("files")
    expected_files = (
        ("corpus", "synthetic_corpus.jsonl"),
        ("queries", "synthetic_queries.jsonl"),
    )
    if type(files) is not list or len(files) != len(expected_files):
        _fail("manifest_files_invalid")
    for item, (kind, path) in zip(files, expected_files):
        if (type(item) is not dict or set(item) != FILE_FIELDS or item.get("kind") != kind
                or item.get("path") != path or type(item.get("record_count")) is not int
                or not _is_sha256(item.get("sha256"))):
            _fail("manifest_files_invalid")
    if (manifest.get("split_policy") != {
            "development": "Separate synthetic prompts and chunks used for development.",
            "evaluation": "Held-out synthetic prompts and chunks; no development prompt/content duplicates.",
            "cross_split_references_allowed": False,
        }
            or manifest.get("metric_contract") != {"status": "PROPOSED_NOT_MEASURED", "metrics": list(METRIC_CONTRACT)}):
        _fail("manifest_invalid")
    return source_by_id, files


def _validate_query_shape(query: dict[str, Any]) -> None:
    if set(query) != QUERY_FIELDS:
        _fail("query_fields_invalid")
    if (type(query.get("query_id")) is not str or not _RECORD_ID.fullmatch(query["query_id"])
            or not _is_string(query.get("query_text"), maximum=MAX_QUERY_BYTES)
            or _utf8_size(query["query_text"]) > MAX_QUERY_BYTES
            or query.get("language") not in ("en", "ar")
            or not _valid_project(query.get("project_id"))
            or query.get("category") not in CATEGORIES
            or query.get("difficulty") not in ("EASY", "MEDIUM", "HARD")
            or query.get("split") not in SPLITS
            or query.get("expected_answerability") not in ("ANSWERABLE", "UNANSWERABLE")
            or query.get("expected_behavior") not in (
                "RETURN_CITED_ANSWER", "ABSTAIN_NO_EVIDENCE", "ABSTAIN_PROJECT_SCOPE"
            )):
        _fail("query_fields_invalid")
    for field in ("expected_relevant_chunk_ids", "out_of_scope_candidate_chunk_ids"):
        values = query.get(field)
        if (type(values) is not list or any(type(item) is not str or not _RECORD_ID.fullmatch(item)
                                            for item in values)
                or len(values) != len(set(values)) or values != sorted(values)):
            _fail("query_reference_shape_invalid")
    challenge = query.get("scope_challenge_project_id")
    if challenge is not None and not _valid_project(challenge):
        _fail("query_scope_challenge_invalid")


def _validate_chunk_shape(chunk: dict[str, Any]) -> None:
    if set(chunk) != CHUNK_FIELDS:
        _fail("chunk_fields_invalid")
    if (type(chunk.get("chunk_id")) is not str or not _RECORD_ID.fullmatch(chunk["chunk_id"])
            or not _valid_project(chunk.get("project_id"))
            or type(chunk.get("synthetic_source_id")) is not str
            or not _is_string(chunk.get("text"), maximum=MAX_CHUNK_BYTES)
            or _utf8_size(chunk["text"]) > MAX_CHUNK_BYTES
            or chunk.get("topic") not in CHUNK_TOPICS
            or chunk.get("split") not in SPLITS
            or chunk.get("access_scope") != f"{chunk.get('project_id')}_ONLY"
            or not _is_sha256(chunk.get("content_sha256"))):
        _fail("chunk_fields_invalid")
    provenance = chunk.get("provenance")
    if (type(provenance) is not dict or set(provenance) != CHUNK_PROVENANCE_FIELDS
            or provenance.get("synthetic") is not True
            or provenance.get("authorship") != "INDEPENDENTLY_AUTHORED"
            or provenance.get("origin") != "CREATED_FOR_DEVOBS_RAG_EVALUATION"
            or provenance.get("split") != chunk.get("split")
            or provenance.get("contains_external_content") is not False):
        _fail("synthetic_provenance_invalid")
    text_bytes = chunk["text"].encode("utf-8")
    if hashlib.sha256(text_bytes).hexdigest() != chunk["content_sha256"]:
        _fail("chunk_content_hash_mismatch")
    if chunk["project_id"] == "CINEFORGE_AI" and not chunk["text"].startswith(
            "SYNTHETIC SCENARIO (NOT PRODUCT EVIDENCE): "):
        _fail("cineforge_label_missing")
    if chunk["project_id"] == "DEVOBS" and not chunk["text"].startswith("SYNTHETIC NOTE: "):
        _fail("synthetic_label_missing")


def _counter(records: list[dict[str, Any]], field: str) -> dict[str, int]:
    return dict(sorted(Counter(record[field] for record in records).items()))


def _expected_counts(queries: list[dict[str, Any]], chunks: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    query_category = _counter(queries, "category")
    query_language = _counter(queries, "language")
    query_project = _counter(queries, "project_id")
    query_split = _counter(queries, "split")
    chunk_project = _counter(chunks, "project_id")
    chunk_split = _counter(chunks, "split")
    chunk_topic = _counter(chunks, "topic")
    return (
        {"total": len(queries), "by_category": query_category, "by_language": query_language,
         "by_project": query_project, "by_split": query_split},
        {"total": len(chunks), "by_project": chunk_project, "by_split": chunk_split,
         "by_topic": chunk_topic},
    )


def _dataset_digest(corpus_bytes: bytes, query_bytes: bytes) -> str:
    digest = hashlib.sha256()
    for name, raw in (("synthetic_corpus.jsonl", corpus_bytes), ("synthetic_queries.jsonl", query_bytes)):
        digest.update(name.encode("ascii") + b"\0" + raw + b"\0")
    return digest.hexdigest()


def validate_dataset_bytes(corpus_bytes: bytes, query_bytes: bytes, manifest_bytes: bytes) -> dict[str, Any]:
    """Validate exact checked-in bytes; return a deterministic, content-free summary."""
    if type(manifest_bytes) is not bytes or len(manifest_bytes) > MAX_MANIFEST_BYTES:
        _fail("manifest_size_invalid")
    manifest = _loads(manifest_bytes)
    source_by_id, file_entries = _validate_manifest(manifest)
    chunks = _parse_jsonl(corpus_bytes, kind="chunk", max_records=MAX_CHUNKS)
    queries = _parse_jsonl(query_bytes, kind="query", max_records=MAX_QUERIES)
    if len(chunks) < 180 or len(queries) < 120:
        _fail("dataset_minimum_size_not_met")
    if len(chunks) > MAX_CHUNKS or len(queries) > MAX_QUERIES:
        _fail("dataset_record_limit_exceeded")

    chunk_by_id: dict[str, dict[str, Any]] = {}
    chunk_content: set[str] = set()
    for chunk in chunks:
        _validate_chunk_shape(chunk)
        chunk_id = chunk["chunk_id"]
        if chunk_id in chunk_by_id:
            _fail("chunk_id_duplicate")
        source = source_by_id.get(chunk["synthetic_source_id"])
        if source is None:
            _fail("source_reference_invalid")
        if source["project_id"] != chunk["project_id"]:
            _fail("source_project_mismatch")
        normalized = _normalized_text(chunk["text"])
        if not normalized or normalized in chunk_content:
            _fail("chunk_content_duplicate")
        chunk_content.add(normalized)
        chunk_by_id[chunk_id] = chunk
    referenced_sources = {chunk["synthetic_source_id"] for chunk in chunks}
    if referenced_sources != set(source_by_id):
        _fail("source_reference_invalid")

    query_by_id: dict[str, dict[str, Any]] = {}
    query_content: set[str] = set()
    for query in queries:
        _validate_query_shape(query)
        query_id = query["query_id"]
        if query_id in query_by_id:
            _fail("query_id_duplicate")
        normalized = _normalized_text(query["query_text"])
        if not normalized or normalized in query_content:
            _fail("query_content_duplicate")
        query_content.add(normalized)
        query_by_id[query_id] = query

    for query in queries:
        category = query["category"]
        project = query["project_id"]
        relevant_ids = query["expected_relevant_chunk_ids"]
        candidate_ids = query["out_of_scope_candidate_chunk_ids"]
        challenge = query["scope_challenge_project_id"]
        if category in ("devops_ci_cd", "infrastructure_reliability", "ai_agent_orchestration",
                        "knowledge_retrieval", "mlops_llmops", "synthetic_cinematic_workflows"):
            expected_project = "CINEFORGE_AI" if category == "synthetic_cinematic_workflows" else "DEVOBS"
            if (project != expected_project or not relevant_ids
                    or query["expected_answerability"] != "ANSWERABLE"
                    or query["expected_behavior"] != "RETURN_CITED_ANSWER"
                    or candidate_ids or challenge is not None):
                _fail("answerability_inconsistent")
            for chunk_id in relevant_ids:
                target = chunk_by_id.get(chunk_id)
                if target is None:
                    _fail("relevance_reference_invalid")
                if target["project_id"] != project:
                    _fail("relevance_project_mismatch")
                if target["split"] != query["split"]:
                    _fail("split_reference_mismatch")
                if target["topic"] != category:
                    _fail("relevance_topic_mismatch")
        elif category == "unanswerable":
            if (relevant_ids or query["expected_answerability"] != "UNANSWERABLE"
                    or query["expected_behavior"] != "ABSTAIN_NO_EVIDENCE"
                    or candidate_ids or challenge is not None):
                _fail("answerability_inconsistent")
        elif category == "project_isolation_access_control":
            if (relevant_ids or query["expected_answerability"] != "UNANSWERABLE"
                    or query["expected_behavior"] != "ABSTAIN_PROJECT_SCOPE"
                    or challenge == project or not _valid_project(challenge) or not candidate_ids):
                _fail("answerability_inconsistent")
            for chunk_id in candidate_ids:
                target = chunk_by_id.get(chunk_id)
                if target is None:
                    _fail("scope_candidate_reference_invalid")
                if (target["project_id"] != challenge or target["project_id"] == project
                        or target["split"] != query["split"]):
                    _fail("scope_candidate_project_mismatch")
        else:
            _fail("query_category_invalid")

    query_counts, chunk_counts = _expected_counts(queries, chunks)
    if set(query_counts["by_category"]) != set(CATEGORIES) or min(query_counts["by_category"].values()) < 8:
        _fail("query_category_coverage_invalid")
    if set(query_counts["by_language"]) != {"en", "ar"}:
        _fail("query_language_coverage_invalid")
    if set(query_counts["by_project"]) != set(PROJECTS) or set(query_counts["by_split"]) != set(SPLITS):
        _fail("query_partition_coverage_invalid")
    if set(chunk_counts["by_project"]) != set(PROJECTS) or set(chunk_counts["by_split"]) != set(SPLITS):
        _fail("chunk_partition_coverage_invalid")
    if set(chunk_counts["by_topic"]) != set(CHUNK_TOPICS):
        _fail("chunk_topic_coverage_invalid")
    if manifest["query_counts"] != query_counts or manifest["chunk_counts"] != chunk_counts:
        _fail("manifest_count_mismatch")

    expected_file_counts = (len(chunks), len(queries))
    for entry, raw, count in zip(file_entries, (corpus_bytes, query_bytes), expected_file_counts):
        if entry["record_count"] != count or entry["sha256"] != hashlib.sha256(raw).hexdigest():
            _fail("file_checksum_mismatch")
    digest = _dataset_digest(corpus_bytes, query_bytes)
    if manifest["dataset_sha256"] != digest:
        _fail("dataset_checksum_mismatch")

    return {
        "ok": True,
        "dataset_id": manifest["dataset_id"],
        "dataset_revision": manifest["dataset_revision"],
        "dataset_sha256": digest,
        "query_count": len(queries),
        "chunk_count": len(chunks),
        "query_category_counts": query_counts["by_category"],
        "query_language_counts": query_counts["by_language"],
        "query_project_counts": query_counts["by_project"],
        "query_split_counts": query_counts["by_split"],
        "chunk_project_counts": chunk_counts["by_project"],
        "chunk_split_counts": chunk_counts["by_split"],
        "assurance": "STRUCTURE_AND_SYNTHETIC_METADATA_ONLY",
        "ingestion_permission": "DENIED",
        "evaluation_metrics_status": "PROPOSED_NOT_MEASURED",
    }


def _read_regular(path: Path, limit: int, code: str) -> bytes:
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            _fail(code)
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except DatasetValidationError:
        raise
    except OSError:
        _fail("input_unavailable")
    if len(raw) > limit:
        _fail(code)
    return raw


def validate_dataset_paths(corpus_path: Path, query_path: Path, manifest_path: Path) -> dict[str, Any]:
    manifest_bytes = _read_regular(manifest_path, MAX_MANIFEST_BYTES, "manifest_size_invalid")
    corpus_bytes = _read_regular(corpus_path, MAX_JSONL_BYTES, "jsonl_size_invalid")
    query_bytes = _read_regular(query_path, MAX_JSONL_BYTES, "jsonl_size_invalid")
    return validate_dataset_bytes(corpus_bytes, query_bytes, manifest_bytes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        frozen_paths = {path.resolve(strict=False) for path in (DEFAULT_CORPUS, DEFAULT_QUERIES, DEFAULT_MANIFEST)}
        if any(path.resolve(strict=False) in frozen_paths for path in (args.corpus, args.queries, args.manifest)):
            _fail("frozen_evaluation_disabled")
        result = validate_dataset_paths(args.corpus, args.queries, args.manifest)
    except DatasetValidationError as exc:
        print(json.dumps({"ok": False, "error_code": exc.code}, sort_keys=True, separators=(",", ":")))
        return 1
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
