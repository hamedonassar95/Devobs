#!/usr/bin/env python3
"""Validate a local, metadata-only research rights assessment.

This checker performs no network access, document ingestion, rights grant,
reviewer authentication, or authorization. Its output is structure-only.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
import json
from pathlib import Path
import re
import stat
import sys
try:
    from scripts.validate_research_registry import (
        DEFAULT_MANIFEST_PATH,
        MAX_INPUT_BYTES as REGISTRY_MAX_INPUT_BYTES,
        validate_registry_data,
        validate_registry_bytes,
    )
except ModuleNotFoundError:  # Direct `python3 scripts/validate_research_assessment.py` invocation.
    from validate_research_registry import (
        DEFAULT_MANIFEST_PATH,
        MAX_INPUT_BYTES as REGISTRY_MAX_INPUT_BYTES,
        validate_registry_data,
        validate_registry_bytes,
    )


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ASSESSMENT_PATH = ROOT / "knowledge" / "research" / "assessments" / "rag-evaluation.json"
DEFAULT_REGISTRY_PATH = DEFAULT_MANIFEST_PATH
SCHEMA_PATH = ROOT / "knowledge" / "research" / "assessments" / "assessment.schema.json"
MAX_INPUT_BYTES = 64 * 1024
MAX_SCHEMA_BYTES = 64 * 1024
MAX_JSON_DEPTH = 20
SCHEMA_VERSION = 1
REGISTRY_ID = "devobs-research-knowledge"
SOURCE_ID = "rr-ragas-evaluation-paper"
SOURCE_TITLE = "Ragas: Automated Evaluation of Retrieval Augmented Generation"
SOURCE_URL = "https://arxiv.org/abs/2309.15217"
BASE_SHA = "2bffbadc266e05af48371218621310f784b9d2a0"
ASSESSMENT_STATUS = "PENDING_HUMAN_REVIEW"
ASSESSMENT_ID = "rag-evaluation"

TOP_LEVEL_FIELDS = frozenset({
    "schema_version", "assessment_id", "assessment_title", "assessment_date",
    "assessment_status", "assessment_scope", "source_reference",
    "verified_source_metadata", "rights_assessment", "project_relevance",
    "proposed_evaluation_metrics", "synthetic_dataset_requirements",
    "human_approval", "controls", "limitations",
})
SOURCE_REFERENCE_FIELDS = frozenset({
    "registry_id", "source_id", "title", "source_url", "target_project",
})
SOURCE_METADATA_FIELDS = frozenset({
    "title", "authors", "first_submitted", "current_record_id",
    "current_record_updated", "doi", "publication_venue", "checked_at",
    "metadata_evidence",
})
METADATA_EVIDENCE_FIELDS = frozenset({"url", "evidence_type", "verified_fields"})
RIGHTS_FIELDS = frozenset({
    "license_evidence", "policy_evidence_urls", "copyright_holder",
    "third_party_materials", "reuse_conditions_summary",
    "human_rights_review_status", "content_reuse_decision", "source_content_copied",
})
LICENSE_EVIDENCE_FIELDS = frozenset({
    "status", "license_name", "license_uri", "evidence_url", "checked_at", "scope",
})
PROJECT_FIELDS = frozenset({"DEVOBS", "CINEFORGE_AI"})
RELEVANCE_FIELDS = frozenset({"status", "evidence_commit", "repository_evidence", "proposed_use"})
RELEVANCE_EVIDENCE_FIELDS = frozenset({"path", "lines", "finding"})
METRIC_FIELDS = frozenset({
    "metric_id", "name", "category", "definition", "k_values",
    "measurement_method", "implementation_status",
})
DATASET_REQUIREMENT_FIELDS = frozenset({"requirement_id", "requirement"})
HUMAN_APPROVAL_FIELDS = frozenset({
    "required", "status", "decision", "reviewer_identity", "reviewed_at",
    "required_review_items",
})
CONTROL_FIELDS = frozenset({
    "external_ingestion_permission", "source_content_included",
    "source_content_ingested", "embeddings_generated", "paid_api_calls_made",
    "external_runtime_integrations_enabled", "project_scope",
})
METRIC_NAMES = {
    "recall_at_k": ("Recall@K", "RETRIEVAL", [1, 3, 5, 10]),
    "precision_at_k": ("Precision@K", "RETRIEVAL", [1, 3, 5, 10]),
    "mrr": ("Mean Reciprocal Rank", "RETRIEVAL", []),
    "faithfulness": ("Faithfulness", "ANSWER_QUALITY", []),
    "answer_relevance": ("Answer Relevance", "ANSWER_QUALITY", []),
    "citation_accuracy": ("Citation Accuracy", "CITATION_QUALITY", []),
}
METADATA_API_URL = "https://export.arxiv.org/api/query?id_list=2309.15217"
OAI_LICENSE_URL = (
    "https://export.arxiv.org/oai2?verb=GetRecord&metadataPrefix=arXivRaw&"
    "identifier=oai:arXiv.org:2309.15217"
)
POLICY_EVIDENCE_URLS = (
    "https://info.arxiv.org/help/license/index.html",
    "https://info.arxiv.org/help/license/reuse.html",
    "https://creativecommons.org/licenses/by/4.0/",
)
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
SHA_RE = re.compile(r"[0-9a-f]{40}\Z")
SOURCE_ID_RE = re.compile(r"rr-[a-z0-9]+(?:-[a-z0-9]+)*\Z")
METRIC_ID_SET = frozenset(METRIC_NAMES)


class AssessmentInputError(ValueError):
    """A local input failure represented by a fixed, non-sensitive code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise AssessmentInputError("duplicate_json_key")
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    raise AssessmentInputError("invalid_json_constant")


def _parse_json(raw: bytes, maximum: int) -> object:
    if type(raw) is not bytes:
        raise AssessmentInputError("input_invalid")
    if len(raw) > maximum:
        raise AssessmentInputError("input_too_large")
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except AssessmentInputError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        raise AssessmentInputError("malformed_json") from None
    _check_depth(value)
    return value


def _check_depth(value: object) -> None:
    stack = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            raise AssessmentInputError("nesting_too_deep")
        if type(current) is dict:
            stack.extend((child, depth + 1) for child in current.values())
        elif type(current) is list:
            stack.extend((child, depth + 1) for child in current)


def _read_local_regular_file(path: Path, maximum: int, unavailable_code: str) -> bytes:
    try:
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise AssessmentInputError(unavailable_code)
        if metadata.st_size > maximum:
            raise AssessmentInputError("input_too_large")
        with path.open("rb") as stream:
            raw = stream.read(maximum + 1)
    except AssessmentInputError:
        raise
    except OSError:
        raise AssessmentInputError(unavailable_code) from None
    if len(raw) > maximum:
        raise AssessmentInputError("input_too_large")
    return raw


def _is_closed_schema(schema: object, definitions: dict[str, object]) -> bool:
    stack = [schema]
    while stack:
        current = stack.pop()
        if type(current) is dict:
            if current.get("type") == "object":
                properties = current.get("properties")
                required = current.get("required")
                if (current.get("additionalProperties") is not False
                        or type(properties) is not dict
                        or type(required) is not list
                        or set(required) != set(properties)):
                    return False
            reference = current.get("$ref")
            if reference is not None:
                if type(reference) is not str or not reference.startswith("#/$defs/"):
                    return False
                if reference.removeprefix("#/$defs/") not in definitions:
                    return False
            stack.extend(current.values())
        elif type(current) is list:
            stack.extend(current)
    return True


def _schema_contract_is_valid() -> bool:
    try:
        schema = _parse_json(
            _read_local_regular_file(SCHEMA_PATH, MAX_SCHEMA_BYTES, "schema_unavailable"),
            MAX_SCHEMA_BYTES,
        )
    except AssessmentInputError:
        return False
    if type(schema) is not dict:
        return False
    if (schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema"
            or schema.get("type") != "object"
            or schema.get("additionalProperties") is not False
            or type(schema.get("required")) is not list
            or set(schema["required"]) != TOP_LEVEL_FIELDS
            or type(schema.get("properties")) is not dict
            or set(schema["properties"]) != TOP_LEVEL_FIELDS
            or type(schema.get("$defs")) is not dict):
        return False
    properties = schema["properties"]
    if (properties["schema_version"] != {"const": SCHEMA_VERSION}
            or properties["assessment_id"] != {"const": ASSESSMENT_ID}
            or properties["assessment_status"] != {"const": ASSESSMENT_STATUS}
            or properties["assessment_scope"] != {"const": "METADATA_AND_RIGHTS_METADATA_ONLY"}):
        return False
    definitions = schema["$defs"]
    if not {"source_reference", "source_metadata", "rights_assessment", "project_relevance",
            "metric", "dataset_requirement", "human_approval", "controls"}.issubset(definitions):
        return False
    return _is_closed_schema(schema, definitions)


def assessment_schema_is_valid() -> bool:
    """Return whether the local assessment schema matches the validator contract."""
    return _schema_contract_is_valid()


def _valid_text(value: object, maximum: int) -> bool:
    return type(value) is str and bool(value.strip()) and len(value) <= maximum


def _valid_date(value: object) -> bool:
    if type(value) is not str or not DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _valid_datetime(value: object) -> bool:
    if type(value) is not str or not value or len(value) > 35:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _has_fields(value: object, fields: frozenset[str]) -> bool:
    return type(value) is dict and set(value) == fields


def _source_record(reference: object, registry: dict[str, object]) -> dict[str, object] | None:
    if not _has_fields(reference, SOURCE_REFERENCE_FIELDS):
        return None
    source_id = reference.get("source_id")
    if type(source_id) is not str or not SOURCE_ID_RE.fullmatch(source_id):
        return None
    sources = registry.get("sources")
    if type(sources) is not list:
        return None
    matches = [item for item in sources if type(item) is dict and item.get("source_id") == source_id]
    if len(matches) != 1:
        return None
    source = matches[0]
    if (reference.get("registry_id") != REGISTRY_ID
            or reference.get("target_project") != source.get("target_project")
            or reference.get("title") != source.get("title")
            or reference.get("source_url") != source.get("source_url")
            or source.get("source_id") != SOURCE_ID
            or source.get("target_project") != "DEVOBS"
            or source.get("external_ingestion_permission") != "DENIED"):
        return None
    return source


def _validate_metadata(value: object, source: dict[str, object] | None, errors: set[str]) -> None:
    if not _has_fields(value, SOURCE_METADATA_FIELDS):
        errors.add("source_metadata_invalid")
        return
    if source is None:
        errors.add("source_metadata_invalid")
        return
    authors = source.get("authors")
    if (value.get("title") != SOURCE_TITLE
            or value.get("title") != source.get("title")
            or value.get("authors") != authors
            or not isinstance(authors, list)
            or value.get("first_submitted") != "2023-09-26T19:23:54Z"
            or value.get("current_record_id") != "2309.15217v2"
            or value.get("current_record_updated") != "2025-04-28T05:09:12Z"
            or value.get("doi") != "UNKNOWN"
            or value.get("publication_venue") != "UNKNOWN"
            or value.get("checked_at") != "2026-11-28"
            or not _valid_datetime(value.get("first_submitted"))
            or not _valid_datetime(value.get("current_record_updated"))
            or not _valid_date(value.get("checked_at"))):
        errors.add("source_metadata_invalid")

    evidence = value.get("metadata_evidence")
    expected_evidence = [
        {
            "url": METADATA_API_URL,
            "evidence_type": "ARXIV_ATOM_METADATA",
            "verified_fields": [
                "record_id", "title", "authors", "first_submitted", "current_record_updated",
            ],
        },
        {
            "url": OAI_LICENSE_URL,
            "evidence_type": "ARXIV_OAI_LICENSE_METADATA",
            "verified_fields": ["license_uri"],
        },
    ]
    if evidence != expected_evidence:
        errors.add("metadata_evidence_invalid")


def _validate_rights(value: object, errors: set[str]) -> None:
    if not _has_fields(value, RIGHTS_FIELDS):
        errors.add("rights_assessment_invalid")
        if type(value) is not dict or "license_evidence" not in value:
            errors.add("license_evidence_missing")
        return
    license_evidence = value.get("license_evidence")
    if not _has_fields(license_evidence, LICENSE_EVIDENCE_FIELDS):
        errors.add("license_evidence_missing")
        errors.add("license_evidence_invalid")
    elif (license_evidence.get("status") != "OFFICIAL_OAI_RECORD_REPORTS_CC_BY_4_0"
            or license_evidence.get("license_name") != "CC BY 4.0"
            or license_evidence.get("license_uri") != "https://creativecommons.org/licenses/by/4.0/"
            or license_evidence.get("evidence_url") != OAI_LICENSE_URL
            or license_evidence.get("checked_at") != "2026-11-28"
            or license_evidence.get("scope") != (
                "RECORD_LEVEL_METADATA; VERSION_SCOPE_AND_THIRD_PARTY_RIGHTS_REQUIRE_HUMAN_CONFIRMATION"
            )
            or not _valid_date(license_evidence.get("checked_at"))):
        errors.add("license_evidence_invalid")
    if (value.get("policy_evidence_urls") != list(POLICY_EVIDENCE_URLS)
            or value.get("copyright_holder") != "UNKNOWN"
            or value.get("third_party_materials") != "UNKNOWN"
            or not _valid_text(value.get("reuse_conditions_summary"), 1200)
            or value.get("human_rights_review_status") != ASSESSMENT_STATUS
            or value.get("content_reuse_decision") != "NOT_APPROVED"
            or value.get("source_content_copied") is not False):
        errors.add("rights_assessment_invalid")


def _validate_relevance(value: object, source: dict[str, object] | None, errors: set[str]) -> None:
    if not _has_fields(value, PROJECT_FIELDS) or source is None:
        errors.add("project_scope_invalid")
        return
    devobs = value.get("DEVOBS")
    if not _has_fields(devobs, RELEVANCE_FIELDS):
        errors.add("project_scope_invalid")
    else:
        evidence = devobs.get("repository_evidence")
        if (devobs.get("status") != "DIRECT_RESEARCH_RELEVANCE"
                or devobs.get("evidence_commit") != BASE_SHA
                or type(devobs.get("evidence_commit")) is not str
                or not SHA_RE.fullmatch(devobs.get("evidence_commit", ""))
                or not _valid_text(devobs.get("proposed_use"), 800)
                or type(evidence) is not list
                or not 1 <= len(evidence) <= 8
                or any(not _has_fields(item, RELEVANCE_EVIDENCE_FIELDS)
                       or not _valid_text(item.get("path"), 240)
                       or type(item.get("lines")) is not str
                       or not re.fullmatch(r"[0-9]+-[0-9]+", item["lines"])
                       or not _valid_text(item.get("finding"), 512)
                       for item in evidence)):
            errors.add("project_scope_invalid")
    cineforge = value.get("CINEFORGE_AI")
    if not _has_fields(cineforge, RELEVANCE_FIELDS):
        errors.add("project_scope_invalid")
    elif (cineforge.get("status") != "UNVERIFIED"
            or cineforge.get("evidence_commit") != BASE_SHA
            or type(cineforge.get("evidence_commit")) is not str
            or not SHA_RE.fullmatch(cineforge.get("evidence_commit", ""))
            or cineforge.get("repository_evidence") != []
            or not _valid_text(cineforge.get("proposed_use"), 800)):
        errors.add("project_scope_invalid")


def _validate_metrics(value: object, errors: set[str]) -> None:
    if type(value) is not list or len(value) != len(METRIC_NAMES):
        errors.add("metrics_invalid")
        return
    seen: set[str] = set()
    for metric in value:
        if not _has_fields(metric, METRIC_FIELDS):
            errors.add("metrics_invalid")
            continue
        metric_id = metric.get("metric_id")
        if type(metric_id) is not str or metric_id not in METRIC_NAMES or metric_id in seen:
            errors.add("metrics_invalid")
            continue
        seen.add(metric_id)
        expected_name, expected_category, expected_k_values = METRIC_NAMES[metric_id]
        if (metric.get("name") != expected_name
                or metric.get("category") != expected_category
                or metric.get("k_values") != expected_k_values
                or metric.get("implementation_status") != "PROPOSED_NOT_IMPLEMENTED"
                or not _valid_text(metric.get("definition"), 512)
                or not _valid_text(metric.get("measurement_method"), 512)):
            errors.add("metrics_invalid")
    if seen != METRIC_ID_SET:
        errors.add("metrics_invalid")


def _validate_dataset_requirements(value: object, errors: set[str]) -> None:
    if type(value) is not list or not 6 <= len(value) <= 12:
        errors.add("dataset_requirements_invalid")
        return
    ids: list[str] = []
    for item in value:
        if (not _has_fields(item, DATASET_REQUIREMENT_FIELDS)
                or not _valid_text(item.get("requirement_id"), 64)
                or not re.fullmatch(r"[a-z][a-z0-9_]{2,63}", item.get("requirement_id", ""))
                or not _valid_text(item.get("requirement"), 512)):
            errors.add("dataset_requirements_invalid")
            continue
        ids.append(item["requirement_id"])
    if len(ids) != len(set(ids)):
        errors.add("dataset_requirements_invalid")


def _validate_approval(value: object, errors: set[str]) -> None:
    if not _has_fields(value, HUMAN_APPROVAL_FIELDS):
        errors.add("human_approval_not_pending")
        return
    items = value.get("required_review_items")
    if (value.get("required") is not True
            or value.get("status") != ASSESSMENT_STATUS
            or value.get("decision") != "NOT_GRANTED"
            or value.get("reviewer_identity") != "NOT_RECORDED"
            or value.get("reviewed_at") is not None
            or type(items) is not list
            or not 3 <= len(items) <= 8
            or any(not _valid_text(item, 512) for item in items)
            or len(items) != len(set(items))):
        errors.add("human_approval_not_pending")


def _validate_controls(value: object, errors: set[str]) -> None:
    if not _has_fields(value, CONTROL_FIELDS):
        errors.add("controls_invalid")
        if type(value) is dict and value.get("external_ingestion_permission") != "DENIED":
            errors.add("ingestion_not_denied")
        return
    if value.get("external_ingestion_permission") != "DENIED":
        errors.add("ingestion_not_denied")
    if (value.get("source_content_included") is not False
            or value.get("source_content_ingested") is not False
            or value.get("embeddings_generated") is not False
            or value.get("paid_api_calls_made") is not False
            or value.get("external_runtime_integrations_enabled") is not False
            or value.get("project_scope") != "DEVOBS_ONLY"):
        errors.add("controls_invalid")


def _report(errors: set[str], assessment: object) -> dict[str, object]:
    valid = type(assessment) is dict
    status = assessment.get("assessment_status") if valid else None
    controls = assessment.get("controls") if valid else None
    ingestion = "DENIED"
    if type(controls) is dict and controls.get("external_ingestion_permission") != "DENIED":
        ingestion = "BLOCKED"
    return {
        "assurance": "STRUCTURE_ONLY_NOT_AUTHORIZATION",
        "assessment_id": ASSESSMENT_ID,
        "assessment_status": ASSESSMENT_STATUS if status == ASSESSMENT_STATUS else "INVALID",
        "error_codes": sorted(errors),
        "ingestion_permission": ingestion,
        "ok": not errors,
        "source_id": SOURCE_ID,
    }


def validate_assessment_data(assessment: object, registry: object) -> dict[str, object]:
    """Validate parsed local values against the source registry and fixed v1 policy."""
    errors: set[str] = set()
    if not _schema_contract_is_valid():
        errors.add("assessment_schema_invalid")
    registry_report = validate_registry_data(registry)
    if not registry_report.get("ok"):
        errors.add("source_registry_invalid")
    if type(assessment) is not dict:
        errors.add("root_invalid")
        return _report(errors, assessment)
    if set(assessment) != TOP_LEVEL_FIELDS:
        errors.add("root_fields_invalid")

    if (type(assessment.get("schema_version")) is not int
            or assessment.get("schema_version") != SCHEMA_VERSION
            or assessment.get("assessment_id") != ASSESSMENT_ID
            or assessment.get("assessment_title") != "Guide to Evaluating LLM and RAG Systems"
            or not _valid_date(assessment.get("assessment_date"))
            or assessment.get("assessment_status") != ASSESSMENT_STATUS
            or assessment.get("assessment_scope") != "METADATA_AND_RIGHTS_METADATA_ONLY"):
        errors.add("assessment_metadata_invalid")

    source = _source_record(assessment.get("source_reference"), registry) if not errors.intersection(
        {"source_registry_invalid"}
    ) else None
    if source is None:
        errors.add("source_reference_invalid")
    _validate_metadata(assessment.get("verified_source_metadata"), source, errors)
    _validate_rights(assessment.get("rights_assessment"), errors)
    _validate_relevance(assessment.get("project_relevance"), source, errors)
    _validate_metrics(assessment.get("proposed_evaluation_metrics"), errors)
    _validate_dataset_requirements(assessment.get("synthetic_dataset_requirements"), errors)
    _validate_approval(assessment.get("human_approval"), errors)
    _validate_controls(assessment.get("controls"), errors)

    limitations = assessment.get("limitations")
    if (type(limitations) is not list or not 1 <= len(limitations) <= 12
            or any(not _valid_text(item, 512) for item in limitations)
            or len(limitations) != len(set(limitations))):
        errors.add("limitations_invalid")
    return _report(errors, assessment)


def validate_assessment_bytes(raw: bytes, registry_raw: bytes | None = None) -> dict[str, object]:
    """Validate bounded JSON bytes; the registry is local and never URL-resolved."""
    try:
        assessment = _parse_json(raw, MAX_INPUT_BYTES)
    except AssessmentInputError as exc:
        return _report({exc.code}, None)
    if registry_raw is None:
        try:
            registry_raw = _read_local_regular_file(
                DEFAULT_REGISTRY_PATH, REGISTRY_MAX_INPUT_BYTES, "source_registry_unavailable"
            )
        except AssessmentInputError as exc:
            return _report({exc.code}, assessment)
    registry_report = validate_registry_bytes(registry_raw)
    if not registry_report.get("ok"):
        return _report({"source_registry_invalid"}, assessment)
    try:
        registry = _parse_json(registry_raw, REGISTRY_MAX_INPUT_BYTES)
    except AssessmentInputError:
        return _report({"source_registry_invalid"}, assessment)
    return validate_assessment_data(assessment, registry)


def format_validation_report(report: dict[str, object]) -> str:
    """Render deterministic JSON containing only fixed identifiers and error codes."""
    return json.dumps(report, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_ASSESSMENT_PATH,
                        help="local assessment JSON (default: checked-in assessment)")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY_PATH,
                        help="local research registry JSON; never fetched from its source URLs")
    args = parser.parse_args(argv)
    try:
        raw = _read_local_regular_file(args.input, MAX_INPUT_BYTES, "input_unavailable")
        registry_raw = _read_local_regular_file(
            args.registry, REGISTRY_MAX_INPUT_BYTES, "source_registry_unavailable"
        )
    except AssessmentInputError as exc:
        print(format_validation_report(_report({exc.code}, None)))
        return 2
    report = validate_assessment_bytes(raw, registry_raw)
    print(format_validation_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
