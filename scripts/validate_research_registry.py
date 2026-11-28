#!/usr/bin/env python3
"""Validate the offline, metadata-only research source registry.

This validator does not fetch source URLs, authorize source use, ingest content,
or authenticate project/tenant identity. Its output contains only fixed error
codes and aggregate counts.
"""

from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
import stat
import sys
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST_PATH = ROOT / "knowledge" / "research" / "source_manifest.json"
SCHEMA_PATH = ROOT / "knowledge" / "research" / "source_manifest.schema.json"
MAX_INPUT_BYTES = 256 * 1024
MAX_SCHEMA_BYTES = 64 * 1024
MAX_JSON_DEPTH = 16
SCHEMA_VERSION = 1
REGISTRY_ID = "devobs-research-knowledge"

TOP_LEVEL_FIELDS = frozenset({
    "schema_version", "registry_id", "updated_at", "defaults",
    "topic_coverage", "sources",
})
DEFAULT_FIELDS = frozenset({
    "external_ingestion_permission", "source_content_copied",
    "derived_embeddings_included", "human_approval_required", "project_isolation",
})
SOURCE_FIELDS = frozenset({
    "source_id", "topic", "title", "authors", "publication_year", "source_url",
    "license_status", "verification_status", "target_project", "proposed_capabilities",
    "evidence_reference", "implementation_status", "human_approval_required",
    "external_ingestion_permission",
})
EVIDENCE_FIELDS = frozenset({
    "source_url", "metadata_url", "checked_at", "verified_fields", "scope",
})
TOPICS = (
    "Vector Databases and Hybrid RAG",
    "LLM and RAG Evaluation",
    "Agentic Design Patterns",
    "Multimodal AI",
    "Model Context Protocol",
    "Video Diffusion Architecture",
    "Intelligent Video Processing",
    "MLOps and LLMOps",
)
PROJECTS = frozenset({"DEVOBS", "CINEFORGE_AI"})
LICENSE_STATES = frozenset({"UNKNOWN", "VERIFIED_OPEN_LICENSE", "RESTRICTED"})
VERIFICATION_STATES = frozenset({
    "VERIFIED_METADATA_ONLY", "PARTIAL_METADATA", "UNKNOWN",
})
IMPLEMENTATION_STATES = frozenset({"PARTIAL", "PLANNED", "UNVERIFIED"})
VERIFIED_METADATA_FIELDS = frozenset({"title", "authors", "publication_year", "source_url"})
OFFICIAL_HOSTS = frozenset({
    "qdrant.tech", "arxiv.org", "export.arxiv.org", "anthropic.com", "www.anthropic.com",
    "modelcontextprotocol.io", "docs.cloud.google.com", "mlflow.org",
})
SOURCE_ID_RE = re.compile(r"rr-[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
EXPECTED_DEFAULTS = {
    "external_ingestion_permission": "DENIED",
    "source_content_copied": False,
    "derived_embeddings_included": False,
    "human_approval_required": True,
    "project_isolation": "SINGLE_PROJECT_PER_RECORD",
}


class RegistryInputError(ValueError):
    """An input failure represented by a fixed non-sensitive code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise RegistryInputError("duplicate_json_key")
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    raise RegistryInputError("invalid_json_constant")


def _parse_json(raw: bytes, limit: int) -> object:
    if len(raw) > limit:
        raise RegistryInputError("input_too_large")
    try:
        value = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except RegistryInputError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        raise RegistryInputError("malformed_json") from None
    _check_depth(value)
    return value


def _check_depth(value: object) -> None:
    stack = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            raise RegistryInputError("nesting_too_deep")
        if type(current) is dict:
            stack.extend((child, depth + 1) for child in current.values())
        elif type(current) is list:
            stack.extend((child, depth + 1) for child in current)


def _local_regular_file(path: Path, limit: int, error_code: str) -> bytes:
    try:
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise RegistryInputError(error_code)
        if metadata.st_size > limit:
            raise RegistryInputError("input_too_large")
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except RegistryInputError:
        raise
    except OSError:
        raise RegistryInputError(error_code) from None
    if len(raw) > limit:
        raise RegistryInputError("input_too_large")
    return raw


def _schema_contract_is_valid() -> bool:
    try:
        schema = _parse_json(_local_regular_file(SCHEMA_PATH, MAX_SCHEMA_BYTES, "schema_unavailable"), MAX_SCHEMA_BYTES)
    except RegistryInputError:
        return False
    if type(schema) is not dict:
        return False
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        return False
    if schema.get("type") != "object" or schema.get("additionalProperties") is not False:
        return False
    if type(schema.get("required")) is not list or set(schema["required"]) != TOP_LEVEL_FIELDS:
        return False
    if type(schema.get("properties")) is not dict or set(schema["properties"]) != TOP_LEVEL_FIELDS:
        return False
    properties = schema["properties"]
    if properties["schema_version"] != {"const": SCHEMA_VERSION}:
        return False
    if properties["registry_id"] != {"const": REGISTRY_ID}:
        return False
    defaults = properties["defaults"]
    if (type(defaults) is not dict or defaults.get("type") != "object"
            or defaults.get("additionalProperties") is not False
            or type(defaults.get("required")) is not list
            or set(defaults["required"]) != DEFAULT_FIELDS
            or type(defaults.get("properties")) is not dict
            or set(defaults["properties"]) != DEFAULT_FIELDS):
        return False
    for key, value in EXPECTED_DEFAULTS.items():
        if defaults["properties"][key] != {"const": value}:
            return False
    topic_schema = properties["topic_coverage"]
    if (type(topic_schema) is not dict or topic_schema.get("type") != "array"
            or topic_schema.get("minItems") != len(TOPICS)
            or topic_schema.get("maxItems") != len(TOPICS)
            or topic_schema.get("uniqueItems") is not True
            or topic_schema.get("items") != {"enum": list(TOPICS)}):
        return False
    sources = properties["sources"]
    if type(sources) is not dict or sources.get("type") != "array":
        return False
    record = sources.get("items")
    if (type(record) is not dict or record.get("type") != "object"
            or record.get("additionalProperties") is not False
            or type(record.get("required")) is not list
            or set(record["required"]) != SOURCE_FIELDS
            or type(record.get("properties")) is not dict
            or set(record["properties"]) != SOURCE_FIELDS):
        return False
    record_properties = record["properties"]
    expected_enums = {
        "topic": set(TOPICS),
        "target_project": PROJECTS,
        "license_status": LICENSE_STATES,
        "verification_status": VERIFICATION_STATES,
        "implementation_status": IMPLEMENTATION_STATES,
    }
    for key, expected in expected_enums.items():
        definition = record_properties[key]
        if type(definition) is not dict or set(definition.get("enum", [])) != expected:
            return False
    for key, expected in {
        "human_approval_required": {"const": True},
        "external_ingestion_permission": {"const": "DENIED"},
        "source_id": {"type": "string", "pattern": r"^rr-[a-z0-9]+(?:-[a-z0-9]+)*$", "maxLength": 80},
    }.items():
        if record_properties[key] != expected:
            return False
    evidence = record_properties["evidence_reference"]
    if (type(evidence) is not dict or evidence.get("type") != "object"
            or evidence.get("additionalProperties") is not False
            or type(evidence.get("required")) is not list
            or set(evidence["required"]) != EVIDENCE_FIELDS
            or type(evidence.get("properties")) is not dict
            or set(evidence["properties"]) != EVIDENCE_FIELDS
            or evidence["properties"].get("scope") != {"const": "METADATA_ONLY_NO_CONTENT_RETAINED"}):
        return False
    return True


def _valid_date(value: object) -> bool:
    if type(value) is not str or not ISO_DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _valid_https_url(value: object, *, metadata_url: bool = False) -> bool:
    if type(value) is not str or not value or len(value) > 2048 or any(char.isspace() for char in value):
        return False
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    if (parsed.scheme != "https" or hostname not in OFFICIAL_HOSTS
            or parsed.username is not None or parsed.password is not None
            or port is not None or not parsed.path.startswith("/") or parsed.fragment):
        return False
    if not metadata_url and parsed.query:
        return False
    return True


def _valid_defaults(value: object) -> bool:
    if type(value) is not dict or set(value) != DEFAULT_FIELDS:
        return False
    return all(type(value[key]) is type(expected) and value[key] == expected
               for key, expected in EXPECTED_DEFAULTS.items())


def _valid_evidence(record: dict[str, object]) -> bool:
    evidence = record["evidence_reference"]
    if type(evidence) is not dict or set(evidence) != EVIDENCE_FIELDS:
        return False
    if evidence["source_url"] != record["source_url"]:
        return False
    if not _valid_https_url(evidence["source_url"]):
        return False
    if not _valid_https_url(evidence["metadata_url"], metadata_url=True):
        return False
    if not _valid_date(evidence["checked_at"]):
        return False
    fields = evidence["verified_fields"]
    if (type(fields) is not list
            or any(type(field) is not str for field in fields)
            or len(fields) != len(set(fields))
            or not set(fields).issubset(VERIFIED_METADATA_FIELDS)
            or not {"title", "source_url"}.issubset(fields)):
        return False
    if record["authors"] != ["UNKNOWN"] and "authors" not in fields:
        return False
    if record["publication_year"] != "UNKNOWN" and "publication_year" not in fields:
        return False
    return evidence["scope"] == "METADATA_ONLY_NO_CONTENT_RETAINED"


def _valid_source(record: object) -> bool:
    if type(record) is not dict or set(record) != SOURCE_FIELDS:
        return False
    if type(record["source_id"]) is not str or not SOURCE_ID_RE.fullmatch(record["source_id"]):
        return False
    if type(record["topic"]) is not str or record["topic"] not in TOPICS:
        return False
    if (type(record["title"]) is not str or not record["title"].strip()
            or len(record["title"]) > 240):
        return False
    authors = record["authors"]
    if (type(authors) is not list or not 1 <= len(authors) <= 32
            or any(type(author) is not str or not author.strip() or len(author) > 120 for author in authors)
            or ("UNKNOWN" in authors and authors != ["UNKNOWN"])):
        return False
    year = record["publication_year"]
    if year != "UNKNOWN" and (type(year) is not int or not 1900 <= year <= 2100):
        return False
    if not _valid_https_url(record["source_url"]):
        return False
    if type(record["license_status"]) is not str or record["license_status"] not in LICENSE_STATES:
        return False
    if (type(record["verification_status"]) is not str
            or record["verification_status"] not in VERIFICATION_STATES):
        return False
    if type(record["target_project"]) is not str or record["target_project"] not in PROJECTS:
        return False
    capabilities = record["proposed_capabilities"]
    if (type(capabilities) is not list or not 1 <= len(capabilities) <= 5
            or any(type(item) is not str or not item.strip() or len(item) > 256 for item in capabilities)):
        return False
    if (type(record["implementation_status"]) is not str
            or record["implementation_status"] not in IMPLEMENTATION_STATES):
        return False
    if type(record["human_approval_required"]) is not bool or record["human_approval_required"] is not True:
        return False
    if record["external_ingestion_permission"] != "DENIED":
        return False
    return _valid_evidence(record)


def validate_registry_data(registry: object) -> dict[str, object]:
    """Return a deterministic, sanitized validation result for parsed JSON."""
    errors: set[str] = set()
    if type(registry) is not dict:
        return {"ok": False, "error_codes": ["root_invalid"], "source_count": 0, "topic_count": 0}
    try:
        schema_is_valid = _schema_contract_is_valid()
    except (KeyError, TypeError, ValueError):
        schema_is_valid = False
    if not schema_is_valid:
        errors.add("schema_invalid")
    if set(registry) != TOP_LEVEL_FIELDS:
        errors.add("root_fields_invalid")
    if registry.get("schema_version") != SCHEMA_VERSION or type(registry.get("schema_version")) is not int:
        errors.add("schema_version_unsupported")
    if registry.get("registry_id") != REGISTRY_ID:
        errors.add("registry_id_invalid")
    if not _valid_date(registry.get("updated_at")):
        errors.add("updated_at_invalid")
    if not _valid_defaults(registry.get("defaults")):
        errors.add("defaults_invalid")
    coverage = registry.get("topic_coverage")
    if (type(coverage) is not list or tuple(coverage) != TOPICS):
        errors.add("topic_coverage_invalid")
    sources = registry.get("sources")
    if type(sources) is not list or not 8 <= len(sources) <= 64:
        errors.add("source_count_invalid")
        sources = []
    ids: list[str] = []
    observed_topics: set[str] = set()
    for record in sources:
        if type(record) is dict:
            source_id = record.get("source_id")
            if type(source_id) is str:
                ids.append(source_id)
            topic = record.get("topic")
            if type(topic) is str:
                observed_topics.add(topic)
            if record.get("external_ingestion_permission") != "DENIED":
                errors.add("external_ingestion_not_denied")
            if record.get("human_approval_required") is not True:
                errors.add("human_approval_required")
        try:
            source_is_valid = _valid_source(record)
        except (KeyError, TypeError, ValueError):
            source_is_valid = False
        if not source_is_valid:
            errors.add("source_record_invalid")
    if len(ids) != len(set(ids)):
        errors.add("duplicate_source_id")
    if observed_topics != set(TOPICS):
        errors.add("topic_coverage_invalid")
    return {
        "ok": not errors,
        "error_codes": sorted(errors),
        "source_count": len(sources),
        "topic_count": len(observed_topics.intersection(TOPICS)),
    }


def validate_registry_bytes(raw: bytes) -> dict[str, object]:
    """Parse a bounded manifest and return a content-free report."""
    try:
        registry = _parse_json(raw, MAX_INPUT_BYTES)
    except RegistryInputError as exc:
        return {"ok": False, "error_codes": [exc.code], "source_count": 0, "topic_count": 0}
    return validate_registry_data(registry)


def format_validation_report(report: dict[str, object]) -> str:
    """Render stable JSON containing no source values or error excerpts."""
    return json.dumps(report, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_MANIFEST_PATH,
                        help="local JSON metadata registry (default: checked-in manifest)")
    args = parser.parse_args(argv)
    try:
        raw = _local_regular_file(args.input, MAX_INPUT_BYTES, "input_unavailable")
    except RegistryInputError as exc:
        print(format_validation_report({
            "ok": False, "error_codes": [exc.code], "source_count": 0, "topic_count": 0,
        }))
        return 2
    report = validate_registry_bytes(raw)
    print(format_validation_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
