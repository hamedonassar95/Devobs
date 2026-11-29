#!/usr/bin/env python3
"""Validate the pending RAG metric contract against local synthetic evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import stat
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

try:
    from scripts.knowledge_evaluation_access import SealedAccessError, require_sealed_access
except ModuleNotFoundError:  # Direct script execution from scripts/.
    from knowledge_evaluation_access import SealedAccessError, require_sealed_access

try:
    from scripts.evaluate_synthetic_rag import (
        APPROVED_DATASET_SHA256,
        DEFAULT_CORPUS,
        DEFAULT_MANIFEST,
        DEFAULT_QUERIES,
        MAX_JSONL_BYTES,
        MAX_MANIFEST_BYTES,
        RAGEvaluationError,
        _parse_jsonl,
        _read_local_file,
        assess_metric_target,
        compute_precision_contract_metrics,
        evaluate_dataset_bytes,
        render_report,
    )
    from scripts.validate_synthetic_evaluation import validate_dataset_bytes
except ModuleNotFoundError:  # Direct `python3 scripts/validate_rag_metric_contract.py` invocation.
    from evaluate_synthetic_rag import (
        APPROVED_DATASET_SHA256,
        DEFAULT_CORPUS,
        DEFAULT_MANIFEST,
        DEFAULT_QUERIES,
        MAX_JSONL_BYTES,
        MAX_MANIFEST_BYTES,
        RAGEvaluationError,
        _parse_jsonl,
        _read_local_file,
        assess_metric_target,
        compute_precision_contract_metrics,
        evaluate_dataset_bytes,
        render_report,
    )
    from validate_synthetic_evaluation import validate_dataset_bytes


ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "knowledge/evaluation/metric_contract.json"
SCHEMA_PATH = ROOT / "knowledge/evaluation/metric_contract.schema.json"
HISTORICAL_REPORT_PATH = ROOT / "knowledge/evaluation/reports/ki3-baseline.json"
CONTRACT_VERSION = "devobs-rag-metrics-v2.0.0"
EXPECTED_DATASET_SHA256 = "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9"
EXPECTED_HISTORICAL_REPORT_SHA256 = "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6"
EXPECTED_METRIC_DEFINITIONS_SHA256 = "b91131bfc93b225861ffb591630ac602db8928be83df2c72b8af3363a6e01a4b"
EXPECTED_METRIC_SCHEMA_SHA256 = "639d638dc6b8cf1c5407f6e7f46ff4bfdc6f1b37e3dddcfcc490c6a45b78c56c"
MAX_CONTRACT_BYTES = 128 * 1024
EXPECTED_METRIC_IDS = (
    "precision_at_k",
    "oracle_precision_at_k",
    "normalized_precision_at_k",
    "micro_precision_at_k",
    "recall_at_5",
    "mrr",
    "ndcg_at_5",
    "cross_project_isolation_violations",
    "cross_split_isolation_violations",
)
EXPECTED_CRITERIA = {
    "recall_at_5": (">=", 0.9),
    "normalized_precision_at_5": (">=", 0.95),
    "mrr": (">=", 0.95),
    "ndcg_at_5": (">=", 0.9),
    "cross_project_isolation_violations": ("==", 0),
    "cross_split_isolation_violations": ("==", 0),
}
EXPECTED_HISTORICAL_TARGETS = {
    "recall_at_5": 0.9,
    "precision_at_5": 0.8,
    "mrr": 0.95,
    "ndcg_at_5": 0.9,
}


class MetricContractError(ValueError):
    """A fixed validation code; never embeds source or report content."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise MetricContractError(code)


def _pairs_without_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    output: dict[str, object] = {}
    for key, value in pairs:
        if key in output:
            _fail("duplicate_json_key")
        output[key] = value
    return output


def _reject_constant(_value: str) -> None:
    _fail("invalid_json_constant")


def _parse_json(raw: bytes, code: str) -> object:
    try:
        return json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_pairs_without_duplicates,
            parse_constant=_reject_constant,
        )
    except MetricContractError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail(code)


def _read_bounded_regular_file(path: Path, limit: int, code: str) -> bytes:
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            _fail(code)
        with path.open("rb") as stream:
            content = stream.read(limit + 1)
    except MetricContractError:
        raise
    except OSError:
        _fail(code)
    if len(content) > limit:
        _fail(code)
    return content


def load_contract(path: Path = CONTRACT_PATH) -> dict[str, Any]:
    parsed = _parse_json(_read_bounded_regular_file(path, MAX_CONTRACT_BYTES, "contract_unavailable"), "contract_json_invalid")
    if type(parsed) is not dict:
        _fail("contract_shape_invalid")
    return parsed


def _valid_finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def validate_metric_contract(
    contract: object,
    schema: object,
    dataset_sha256: str = EXPECTED_DATASET_SHA256,
) -> None:
    """Validate the exact v2 contract profile without installing a schema package."""
    if type(contract) is not dict or type(schema) is not dict:
        _fail("contract_schema_or_document_invalid")
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        _fail("contract_schema_version_unsupported")
    schema_digest = hashlib.sha256(
        json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    if schema_digest != EXPECTED_METRIC_SCHEMA_SHA256:
        _fail("contract_schema_integrity_mismatch")
    if schema.get("$id") != "https://devobs.local/schemas/rag-metric-contract-v2.schema.json":
        _fail("contract_schema_identity_invalid")
    required = schema.get("required")
    expected_required = [
        "schema_version", "contract_version", "approval_status", "metric_definitions_sha256", "dataset", "metrics",
        "historical_contract_reference", "proposed_acceptance", "research_reference",
    ]
    if required != expected_required or schema.get("additionalProperties") is not False:
        _fail("contract_schema_required_fields_invalid")
    schema_properties = schema.get("properties")
    schema_defs = schema.get("$defs")
    if (type(schema_properties) is not dict or set(schema_properties) != set(expected_required)
            or type(schema_defs) is not dict
            or set(schema_defs) != {"sha256", "dataset", "metric", "bounds", "historical", "criterion", "proposedAcceptance", "researchReference"}
            or schema.get("type") != "object"):
        _fail("contract_schema_shape_invalid")
    expected_consts = {
        "schema_version": 1,
        "contract_version": CONTRACT_VERSION,
        "approval_status": "PENDING_HUMAN_REVIEW",
    }
    if any(type(schema_properties.get(key)) is not dict or schema_properties[key].get("const") != value
           for key, value in expected_consts.items()):
        _fail("contract_schema_constants_invalid")
    if schema_properties.get("metric_definitions_sha256") != {"$ref": "#/$defs/sha256"}:
        _fail("contract_schema_digest_reference_invalid")
    metrics_shape = schema_properties.get("metrics")
    if (type(metrics_shape) is not dict or metrics_shape.get("type") != "array"
            or metrics_shape.get("minItems") != len(EXPECTED_METRIC_IDS)
            or metrics_shape.get("maxItems") != len(EXPECTED_METRIC_IDS)
            or metrics_shape.get("items") != {"$ref": "#/$defs/metric"}):
        _fail("contract_schema_metrics_invalid")
    metric_definition = schema_defs["metric"]
    metric_properties = metric_definition.get("properties") if type(metric_definition) is dict else None
    if (type(metric_properties) is not dict
            or metric_properties.get("metric_id") != {"enum": list(EXPECTED_METRIC_IDS)}
            or metric_definition.get("additionalProperties") is not False):
        _fail("contract_schema_metric_ids_invalid")
    if set(contract) != set(expected_required):
        _fail("contract_fields_invalid")
    if type(contract.get("schema_version")) is not int or contract["schema_version"] != 1:
        _fail("contract_schema_version_unsupported")
    if contract.get("contract_version") != CONTRACT_VERSION:
        _fail("contract_version_unsupported")
    if contract.get("approval_status") != "PENDING_HUMAN_REVIEW":
        _fail("human_approval_or_activation_boundary_invalid")
    if dataset_sha256 != EXPECTED_DATASET_SHA256:
        _fail("approved_dataset_checksum_mismatch")

    dataset = contract.get("dataset")
    if type(dataset) is not dict or set(dataset) != {"dataset_id", "revision", "sha256"}:
        _fail("contract_dataset_invalid")
    if dataset != {
        "dataset_id": "devobs-synthetic-rag-evaluation",
        "revision": "2026-11-28-v1",
        "sha256": EXPECTED_DATASET_SHA256,
    }:
        _fail("contract_dataset_mismatch")

    metric_rows = contract.get("metrics")
    if type(metric_rows) is not list or tuple(
        item.get("metric_id") if type(item) is dict else None for item in metric_rows
    ) != EXPECTED_METRIC_IDS:
        _fail("contract_metric_ids_invalid")
    canonical_metrics = json.dumps(
        metric_rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    metric_digest = hashlib.sha256(canonical_metrics).hexdigest()
    if (contract.get("metric_definitions_sha256") != metric_digest
            or metric_digest != EXPECTED_METRIC_DEFINITIONS_SHA256):
        _fail("contract_metric_definition_integrity_mismatch")
    for item in metric_rows:
        required_metric_fields = {
            "metric_id", "definition_version", "formula", "aggregation",
            "eligibility", "theoretical_bounds", "zero_denominator",
        }
        if (type(item) is not dict or set(item) != required_metric_fields
                or any(type(item.get(field)) is not str or not item[field]
                       for field in ("definition_version", "formula", "aggregation", "eligibility", "zero_denominator"))):
            _fail("contract_metric_definition_invalid")
        bounds = item.get("theoretical_bounds")
        if type(bounds) is not dict or "mathematical_range" not in bounds:
            _fail("contract_metric_bounds_invalid")
        interval = bounds["mathematical_range"]
        if (type(interval) is not list or len(interval) != 2
                or any(not _valid_finite_number(value) for value in interval)
                or interval[0] > interval[1]):
            _fail("contract_metric_bounds_invalid")
        if any(
            type(value) is float and not math.isfinite(value)
            for value in bounds.values()
        ):
            _fail("contract_metric_bounds_invalid")

    historical = contract.get("historical_contract_reference")
    if type(historical) is not dict:
        _fail("historical_contract_reference_missing")
    if (historical.get("contract_version") != "devobs-rag-evaluator-v1"
            or historical.get("report_path") != "knowledge/evaluation/reports/ki3-baseline.json"
            or historical.get("report_sha256") != EXPECTED_HISTORICAL_REPORT_SHA256
            or historical.get("recorded_acceptance_status") != "BELOW_TARGET"
            or historical.get("recorded_failed_quality_gates") != ["precision_at_5", "mrr", "ndcg_at_5"]
            or historical.get("recorded_thresholds") != EXPECTED_HISTORICAL_TARGETS
            or type(historical.get("disposition")) is not str or not historical["disposition"]):
        _fail("historical_contract_reference_invalid")

    proposed = contract.get("proposed_acceptance")
    if type(proposed) is not dict:
        _fail("human_approval_missing")
    if (proposed.get("approval_status") != "PENDING_HUMAN_REVIEW"
            or proposed.get("active") is not False
            or proposed.get("independent_human_review_required") is not True
            or proposed.get("fresh_evaluation_set_required_before_activation") is not True):
        _fail("human_approval_or_activation_boundary_invalid")
    criteria = proposed.get("criteria")
    if type(criteria) is not list or len(criteria) != len(EXPECTED_CRITERIA):
        _fail("proposed_criteria_invalid")
    observed_criteria: dict[str, dict[str, Any]] = {}
    for criterion in criteria:
        if type(criterion) is not dict or set(criterion) != {"metric_id", "operator", "threshold", "rationale"}:
            _fail("proposed_criteria_invalid")
        metric_id = criterion.get("metric_id")
        expected = EXPECTED_CRITERIA.get(metric_id) if type(metric_id) is str else None
        if (expected is None or metric_id in observed_criteria
                or criterion.get("operator") != expected[0]
                or type(criterion.get("threshold")) not in (int, float)
                or not math.isfinite(criterion["threshold"])
                or criterion["threshold"] != expected[1]
                or type(criterion.get("rationale")) is not str or not criterion["rationale"]):
            _fail("proposed_criteria_invalid")
        observed_criteria[metric_id] = criterion
    if set(observed_criteria) != set(EXPECTED_CRITERIA):
        _fail("proposed_criteria_invalid")

    research = contract.get("research_reference")
    if type(research) is not dict or research != {
        "title": "AI 2027",
        "url": "https://ai-2027.com/",
        "publication_date": "2025-04-03",
        "publication_date_status": "TASK_PROVIDED_NOT_INDEPENDENTLY_VERIFIED",
        "classification": "SPECULATIVE_FORECASTING_REFERENCE",
        "license_status": "UNKNOWN",
        "content_ingestion": "DENIED",
        "use_boundary": research.get("use_boundary") if type(research) is dict else None,
    } or type(research.get("use_boundary")) is not str or not research["use_boundary"]:
        _fail("research_reference_invalid")


def verify_historical_report(contract: dict[str, Any], raw_report: bytes) -> dict[str, Any]:
    """Verify immutable historical bytes and preserve their recorded outcome."""
    reference = contract.get("historical_contract_reference")
    if type(raw_report) is not bytes or type(reference) is not dict:
        _fail("historical_report_missing")
    actual_sha = hashlib.sha256(raw_report).hexdigest()
    if actual_sha != reference.get("report_sha256") or actual_sha != EXPECTED_HISTORICAL_REPORT_SHA256:
        _fail("historical_report_integrity_mismatch")
    report = _parse_json(raw_report, "historical_report_invalid")
    if type(report) is not dict or report.get("acceptance_status") != "BELOW_TARGET":
        _fail("historical_report_status_changed")
    report_dataset = report.get("dataset")
    if type(report_dataset) is not dict or report_dataset.get("dataset_sha256") != EXPECTED_DATASET_SHA256:
        _fail("historical_report_dataset_mismatch")
    failed_gates = report.get("failed_quality_gates")
    failed_queries = report.get("failed_queries")
    if (failed_gates != ["precision_at_5", "mrr", "ndcg_at_5"]
            or type(failed_queries) is not list or len(failed_queries) != 28):
        _fail("historical_report_failure_evidence_changed")
    precision_gate = next(
        (gate for gate in report.get("quality_gates", []) if type(gate) is dict and gate.get("gate_id") == "precision_at_5"),
        None,
    )
    if (type(precision_gate) is not dict or precision_gate.get("outcome") != "BELOW_TARGET"
            or precision_gate.get("target") != 0.8
            or precision_gate.get("target_feasibility") != "UNATTAINABLE_UNDER_CURRENT_LABEL_DENSITY"):
        _fail("historical_report_precision_outcome_changed")
    return {
        "report_sha256": actual_sha,
        "acceptance_status": "BELOW_TARGET",
        "failed_quality_gates": failed_gates,
        "failed_query_count": len(failed_queries),
        "recorded_precision_at_5_target": precision_gate["target"],
        "recorded_precision_at_5_outcome": precision_gate["outcome"],
        "recorded_precision_at_5_maximum_attainable": precision_gate.get("maximum_attainable"),
    }


def _matches_historical_report_except_runtime_python_version(
    evaluation_report: dict[str, Any], raw_report: bytes
) -> bool:
    """Compare all evidence exactly while normalizing interpreter metadata only."""
    historical = _parse_json(raw_report, "historical_report_invalid")
    if type(historical) is not dict:
        _fail("historical_report_invalid")
    current_runtime = evaluation_report.get("runtime")
    historical_runtime = historical.get("runtime")
    if (
        type(current_runtime) is not dict
        or set(current_runtime) != {"python_version"}
        or type(current_runtime.get("python_version")) is not str
        or not current_runtime["python_version"]
        or type(historical_runtime) is not dict
        or set(historical_runtime) != {"python_version"}
        or type(historical_runtime.get("python_version")) is not str
        or not historical_runtime["python_version"]
    ):
        _fail("historical_runtime_metadata_invalid")
    normalized = dict(evaluation_report)
    normalized["runtime"] = historical_runtime
    return render_report(normalized).encode("utf-8") == raw_report


def build_contract_review_report(
    contract: dict[str, Any],
    dataset_sha256: str,
    queries: list[dict[str, Any]],
    corpus: list[dict[str, Any]],
    evaluation_report: dict[str, Any],
    historical_report_bytes: bytes,
) -> dict[str, Any]:
    if dataset_sha256 != EXPECTED_DATASET_SHA256 or contract["dataset"]["sha256"] != dataset_sha256:
        _fail("approved_dataset_checksum_mismatch")
    historical = verify_historical_report(contract, historical_report_bytes)
    if not _matches_historical_report_except_runtime_python_version(evaluation_report, historical_report_bytes):
        _fail("historical_report_reproduction_mismatch")
    if evaluation_report.get("acceptance_status") != "BELOW_TARGET":
        _fail("historical_report_status_changed")
    counts = evaluation_report.get("counts")
    if (type(counts) is not dict or counts.get("evaluated_query_count") != len(queries)
            or counts.get("evaluated_corpus_chunk_count") != len(corpus)):
        _fail("evaluation_evidence_counts_mismatch")

    precision = compute_precision_contract_metrics(
        queries,
        corpus,
        evaluation_report.get("per_query", []),
        k=5,
        split="evaluation",
    )
    existing_held_out = evaluation_report.get("breakdowns", {}).get("by_split", {}).get("evaluation", {}).get("metrics", {})
    existing_precision = existing_held_out.get("precision_at_5")
    if (type(existing_precision) not in (int, float)
            or abs(existing_precision - precision["measured_macro_precision_at_k"]) > 1e-12):
        _fail("independent_precision_cross_check_failed")

    held_out_queries = sum(query.get("split") == "evaluation" for query in queries)
    project_precision: dict[str, dict[str, Any]] = {}
    project_breakdowns = evaluation_report.get("breakdowns", {}).get("evaluation_split", {}).get("by_project", {})
    for project_id in sorted({query["project_id"] for query in queries if query["split"] == "evaluation"}):
        result = compute_precision_contract_metrics(
            queries,
            corpus,
            evaluation_report.get("per_query", []),
            k=5,
            split="evaluation",
            project_id=project_id,
        )
        existing_project_precision = project_breakdowns.get(project_id, {}).get("metrics", {}).get("precision_at_5")
        if (type(existing_project_precision) not in (int, float)
                or abs(existing_project_precision - result["measured_macro_precision_at_k"]) > 1e-12):
            _fail("independent_project_precision_cross_check_failed")
        project_precision[project_id] = result

    old_target = contract["historical_contract_reference"]["recorded_thresholds"]["precision_at_5"]
    legacy_feasibility = assess_metric_target(
        "precision_at_5", old_target, Fraction(precision["theoretical_upper_bound_exact"])
    )
    metric_values = {
        "recall_at_5": existing_held_out.get("recall_at_5"),
        "normalized_precision_at_5": precision["normalized_precision_at_k"],
        "mrr": existing_held_out.get("mrr"),
        "ndcg_at_5": existing_held_out.get("ndcg_at_5"),
        "cross_project_isolation_violations": evaluation_report.get("isolation", {}).get("cross_project_violation_count"),
        "cross_split_isolation_violations": evaluation_report.get("isolation", {}).get("cross_split_violation_count"),
    }
    target_checks: list[dict[str, Any]] = []
    for criterion in contract["proposed_acceptance"]["criteria"]:
        metric_id = criterion["metric_id"]
        actual = metric_values.get(metric_id)
        if criterion["operator"] == ">=":
            upper = 1.0
            feasibility = assess_metric_target(
                metric_id,
                criterion["threshold"],
                upper,
                oracle_precision=precision["oracle_macro_precision_at_k"] if metric_id == "normalized_precision_at_5" else None,
            )
            diagnostic = (
                "NOT_MEASURED" if actual is None
                else "PASS" if actual >= criterion["threshold"]
                else "BELOW_TARGET"
            )
        else:
            feasibility = {"status": "FEASIBLE", "maximum_attainable": 0, "reason": "ZERO_VIOLATIONS_REQUIRED"}
            diagnostic = (
                "NOT_MEASURED" if type(actual) is not int
                else "PASS" if actual == criterion["threshold"]
                else "BLOCKED"
            )
        target_checks.append({
            "metric_id": metric_id,
            "operator": criterion["operator"],
            "threshold": criterion["threshold"],
            "actual_diagnostic_only": actual,
            "target_feasibility": feasibility["status"],
            "target_feasibility_reason": feasibility.get("reason"),
            "diagnostic_comparison": diagnostic,
            "active_acceptance_gate": False,
        })
    any_invalid_new_target = any(item["target_feasibility"] == "INVALID_TARGET" for item in target_checks)
    status = "INVALID_TARGET" if any_invalid_new_target else "PENDING_HUMAN_REVIEW"
    return {
        "schema_version": 1,
        "contract_version": contract["contract_version"],
        "dataset_sha256": dataset_sha256,
        "query_count": len(queries),
        "held_out_query_count": held_out_queries,
        "corpus_chunk_count": len(corpus),
        "contract_status": status,
        "proposed_acceptance_active": False,
        "human_approval_required": True,
        "historical_evidence": historical,
        "historical_target_feasibility": legacy_feasibility,
        "precision_normalization": {
            "k": 5,
            "query_count": precision["query_count"],
            "answerable_query_count": precision["answerable_query_count"],
            "unanswerable_query_count": precision["unanswerable_query_count"],
            "measured_macro_precision_at_5": precision["measured_macro_precision_at_k"],
            "measured_macro_precision_exact": precision["measured_precision_exact"],
            "oracle_macro_precision_at_5": precision["oracle_macro_precision_at_k"],
            "oracle_macro_precision_exact": precision["theoretical_upper_bound_exact"],
            "normalized_precision_at_5": precision["normalized_precision_at_k"],
            "normalized_precision_exact": precision["normalized_precision_exact"],
            "normalization_status": precision["normalization_status"],
            "micro_precision_at_5": precision["micro_precision_at_k"],
            "micro_precision_exact": precision["micro_precision_exact"],
            "micro_relevant_retrieval_count": precision["micro_relevant_retrieval_count"],
            "micro_returned_result_count": precision["micro_returned_result_count"],
            "micro_precision_status": precision["micro_precision_status"],
            "theoretical_upper_bound": precision["theoretical_upper_bound"],
            "aggregation": precision["aggregation"],
        },
        "precision_normalization_by_project": {
            project_id: {
                "classification": (
                    "SYNTHETIC_ONLY_NOT_RUNTIME_VERIFIED" if project_id == "CINEFORGE_AI" else "SYNTHETIC_ONLY"
                ),
                "query_count": result["query_count"],
                "measured_macro_precision_at_5": result["measured_macro_precision_at_k"],
                "oracle_macro_precision_at_5": result["oracle_macro_precision_at_k"],
                "normalized_precision_at_5": result["normalized_precision_at_k"],
                "normalization_status": result["normalization_status"],
                "theoretical_upper_bound_exact": result["theoretical_upper_bound_exact"],
            }
            for project_id, result in project_precision.items()
        },
        "proposed_target_diagnostics": target_checks,
        "isolation_evidence": {
            "cross_project_violation_count": metric_values["cross_project_isolation_violations"],
            "cross_split_violation_count": metric_values["cross_split_isolation_violations"],
            "assurance": "SYNTHETIC_DECLARED_SCOPE_NOT_AUTHENTICATED_RUNTIME_ISOLATION",
        },
        "research_reference": contract["research_reference"],
        "limitations": [
            "Proposed criteria remain inactive and pending independent human review.",
            "A fresh, independently reviewed evaluation set is required before activation; the current held-out scores do not justify the normalized threshold.",
            "Normalized precision is a ratio to a dataset label-derived oracle and is not a standalone retrieval quality guarantee.",
            "The historical report is byte-pinned and retains its original BELOW_TARGET status and all failure records.",
            "Project and split checks use synthetic declared scope and do not prove authenticated runtime tenant isolation.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-sealed-evaluation", action="store_true")
    args = parser.parse_args(argv)
    try:
        require_sealed_access(args.confirm_sealed_evaluation, os.environ)
    except SealedAccessError as exc:
        print(f"RAG metric contract validation failed: {exc.code}", file=sys.stderr)
        return 2
    try:
        contract_raw = _read_bounded_regular_file(CONTRACT_PATH, MAX_CONTRACT_BYTES, "contract_unavailable")
        schema_raw = _read_bounded_regular_file(SCHEMA_PATH, MAX_CONTRACT_BYTES, "contract_schema_unavailable")
        contract = _parse_json(contract_raw, "contract_json_invalid")
        schema = _parse_json(schema_raw, "contract_schema_json_invalid")
        corpus_bytes = _read_local_file(DEFAULT_CORPUS, MAX_JSONL_BYTES)
        query_bytes = _read_local_file(DEFAULT_QUERIES, MAX_JSONL_BYTES)
        manifest_bytes = _read_local_file(DEFAULT_MANIFEST, MAX_MANIFEST_BYTES)
        validation = validate_dataset_bytes(corpus_bytes, query_bytes, manifest_bytes)
        dataset_sha = validation.get("dataset_sha256")
        if dataset_sha != APPROVED_DATASET_SHA256 or dataset_sha != EXPECTED_DATASET_SHA256:
            _fail("approved_dataset_checksum_mismatch")
        validate_metric_contract(contract, schema, dataset_sha)
        evaluation = evaluate_dataset_bytes(corpus_bytes, query_bytes, manifest_bytes)
        history = _read_bounded_regular_file(HISTORICAL_REPORT_PATH, 20 * 1024 * 1024, "historical_report_missing")
        queries = _parse_jsonl(query_bytes)
        corpus = _parse_jsonl(corpus_bytes)
        report = build_contract_review_report(contract, dataset_sha, queries, corpus, evaluation, history)
        sys.stdout.write(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n")
        return 0 if report["contract_status"] == "PENDING_HUMAN_REVIEW" else 2
    except (MetricContractError, RAGEvaluationError) as exc:
        # Validator codes are fixed constants; avoid echoing source or report data.
        code = (
            exc.code
            if type(exc.code) is str and exc.code.isascii() and exc.code.replace("_", "").isalnum()
            else "validation_error"
        )
        print(f"RAG metric contract validation failed: {code}", file=sys.stderr)
        return 2
    except Exception:
        print("RAG metric contract validation failed: internal_error", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
