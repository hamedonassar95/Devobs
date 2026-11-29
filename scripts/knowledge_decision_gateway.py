#!/usr/bin/env python3
"""Offline, deterministic ANSWER / CLARIFY / ABSTAIN decision layer.

This experimental gateway consumes already-ranked lexical evidence. It is not
connected to an application runtime, authenticated identity, or answer model.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import stat
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence

try:
    from scripts.knowledge_retrieval import tokenize
except ModuleNotFoundError:  # Direct script import from scripts/.
    from knowledge_retrieval import tokenize


ROOT = Path(__file__).resolve().parents[1]
DECISION_POLICY_PATH = ROOT / "knowledge/evaluation/v2/decision_policy.json"
POLICY_VERSION = "devobs-knowledge-decision-v1.0.0"
DECISION_ORDER = ("ANSWER", "CLARIFY", "ABSTAIN")
PROJECTS = ("DEVOBS", "CINEFORGE_AI")
MAX_POLICY_BYTES = 64 * 1024
MAX_QUERY_BYTES = 4096
MAX_CANDIDATE_TEXT_BYTES = 16 * 1024


class DecisionGatewayError(ValueError):
    """A bounded validation error containing only a stable error code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise DecisionGatewayError(code)


def _no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail("policy_duplicate_json_key")
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    _fail("policy_json_constant_invalid")


def _strict_json(raw: bytes) -> Any:
    try:
        return json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_no_duplicate_pairs,
            parse_constant=_reject_json_constant,
        )
    except DecisionGatewayError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail("policy_json_invalid")


def _is_finite_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def validate_policy(policy: Any) -> None:
    expected_top = {
        "schema_version", "policy_version", "approval_status", "enabled_for_production",
        "scope_mode", "retrieval_signals", "calibration", "ambiguity_cues",
        "unsupported_scenario_cues", "project_aliases", "diagnostic_targets",
    }
    if type(policy) is not dict or set(policy) != expected_top:
        _fail("policy_shape_invalid")
    if type(policy["schema_version"]) is not int or policy["schema_version"] != 1:
        _fail("policy_schema_version_unsupported")
    if policy["policy_version"] != POLICY_VERSION:
        _fail("policy_version_unsupported")
    if policy["approval_status"] != "PENDING_HUMAN_REVIEW" or policy["enabled_for_production"] is not False:
        _fail("production_activation_or_approval_boundary_invalid")
    if policy["scope_mode"] != "OFFLINE_DECLARED_PROJECT_SCOPE":
        _fail("policy_scope_mode_invalid")

    signals = policy["retrieval_signals"]
    if (type(signals) is not dict or set(signals) != {
            "score_semantics", "candidate_limit", "supporting_chunk_limit", "query_term_coverage"
    } or signals["score_semantics"] != "RAW_BM25_NOT_A_PROBABILITY"
            or type(signals["candidate_limit"]) is not int or not 1 <= signals["candidate_limit"] <= 10
            or type(signals["supporting_chunk_limit"]) is not int
            or not 1 <= signals["supporting_chunk_limit"] <= signals["candidate_limit"]
            or signals["query_term_coverage"] != "UNIQUE_QUERY_TERMS_COVERED_BY_UNION_OF_TOP_THREE_CANDIDATES"):
        _fail("policy_retrieval_signals_invalid")

    calibration = policy["calibration"]
    calibration_fields = {
        "method", "folds", "stratification_label_use", "threshold_selection_objective",
        "tie_breakers", "minimum_lexical_score_candidates", "minimum_query_term_coverage_candidates",
    }
    if type(calibration) is not dict or set(calibration) != calibration_fields:
        _fail("policy_calibration_invalid")
    if (calibration["method"] != "DETERMINISTIC_STRATIFIED_4_FOLD"
            or type(calibration["folds"]) is not int or calibration["folds"] != 4
            or calibration["stratification_label_use"] != "CALIBRATION_FOLD_ASSIGNMENT_ONLY"
            or calibration["threshold_selection_objective"] != "THREE_CLASS_MACRO_F1"):
        _fail("policy_calibration_method_invalid")
    expected_tie_breakers = [
        "LOWER_FALSE_ANSWER_RATE", "HIGHER_ANSWERABLE_ACCEPTANCE",
        "LOWER_LEXICAL_SCORE_THRESHOLD", "LOWER_QUERY_TERM_COVERAGE_THRESHOLD",
    ]
    if calibration["tie_breakers"] != expected_tie_breakers:
        _fail("policy_calibration_tie_breakers_invalid")
    score_grid = calibration["minimum_lexical_score_candidates"]
    coverage_grid = calibration["minimum_query_term_coverage_candidates"]
    if (type(score_grid) is not list or not score_grid
            or any(not _is_finite_number(value) or value < 0 for value in score_grid)
            or score_grid != sorted(set(score_grid))):
        _fail("policy_score_grid_invalid")
    if (type(coverage_grid) is not list or not coverage_grid
            or any(not _is_finite_number(value) or not 0 < value <= 1 for value in coverage_grid)
            or coverage_grid != sorted(set(coverage_grid))):
        _fail("policy_coverage_grid_invalid")

    for field in ("ambiguity_cues", "unsupported_scenario_cues"):
        cues = policy[field]
        if type(cues) is not dict or set(cues) != {"english", "arabic"}:
            _fail("policy_text_cues_invalid")
        for language in ("english", "arabic"):
            items = cues[language]
            if (type(items) is not list or not items or any(type(item) is not str or not item for item in items)
                    or len(items) != len(set(items))):
                _fail("policy_text_cues_invalid")
    aliases = policy["project_aliases"]
    if type(aliases) is not dict or set(aliases) != set(PROJECTS):
        _fail("policy_project_aliases_invalid")
    for items in aliases.values():
        if (type(items) is not list or not items
                or any(type(item) is not str or not item for item in items)
                or len(items) != len(set(items))):
            _fail("policy_project_aliases_invalid")
    targets = policy["diagnostic_targets"]
    required_targets = {
        "macro_f1": (">=", 0.85),
        "false_answer_rate_on_unanswerable": ("<=", 0.05),
        "answerable_query_acceptance_rate": (">=", 0.9),
        "correct_abstention_rate": (">=", 0.9),
        "correct_clarification_rate": (">=", 0.8),
        "cross_project_leakage_count": ("==", 0),
    }
    if type(targets) is not dict or set(targets) != set(required_targets):
        _fail("policy_diagnostic_targets_invalid")
    for name, (operator, threshold) in required_targets.items():
        if targets[name] != {"operator": operator, "threshold": threshold}:
            _fail("policy_diagnostic_target_mutated")


def load_policy(path: Path = DECISION_POLICY_PATH) -> dict[str, Any]:
    if not isinstance(path, Path) or path.is_symlink() or path.resolve(strict=False) != DECISION_POLICY_PATH.resolve(strict=False):
        _fail("policy_path_invalid")
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_POLICY_BYTES:
            _fail("policy_file_invalid")
        raw = path.read_bytes()
    except DecisionGatewayError:
        raise
    except OSError:
        _fail("policy_unavailable")
    if len(raw) > MAX_POLICY_BYTES:
        _fail("policy_file_invalid")
    policy = _strict_json(raw)
    validate_policy(policy)
    return policy


DEFAULT_POLICY = load_policy()


def _base_result(decision: str, reason: str, *, version: str = POLICY_VERSION,
                 signals: Mapping[str, Any] | None = None,
                 support: Sequence[str] = ()) -> dict[str, Any]:
    return {
        "decision": decision,
        "reason_codes": [reason],
        "supporting_chunk_ids": list(support),
        "evidence_signals": dict(signals or {}),
        "policy_version": version,
    }


def _blocked(reason: str, *, signals: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return _base_result("ABSTAIN", reason, signals={"input_valid": False, **dict(signals or {})})


def _validate_thresholds(thresholds: Any, policy: dict[str, Any]) -> tuple[float, float]:
    if type(thresholds) is not dict or set(thresholds) != {
            "minimum_lexical_score", "minimum_query_term_coverage"
    }:
        _fail("thresholds_invalid")
    score = thresholds["minimum_lexical_score"]
    coverage = thresholds["minimum_query_term_coverage"]
    calibration = policy["calibration"]
    if score not in calibration["minimum_lexical_score_candidates"]:
        _fail("threshold_score_not_calibrated")
    if coverage not in calibration["minimum_query_term_coverage_candidates"]:
        _fail("threshold_coverage_not_calibrated")
    return float(score), float(coverage)


def _contains_marker(text: str, marker: str) -> bool:
    marker = marker.casefold()
    if marker.startswith(" ") or marker.endswith(" "):
        return marker in text
    return marker in text


def _matching_cues(text: str, policy: dict[str, Any], field: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    cues = policy[field]
    matched = [language for language in ("english", "arabic")
               if any(_contains_marker(normalized, cue) for cue in cues[language])]
    return matched


def _alias_present(text: str, alias: str) -> bool:
    pattern = r"(?<![\w])" + re.escape(alias.casefold()) + r"(?![\w])"
    return re.search(pattern, text) is not None


def _validate_query(query: Any) -> tuple[str, str]:
    if type(query) is not dict or set(query) != {"query_text", "project_id"}:
        _fail("query_shape_invalid")
    text, project = query["query_text"], query["project_id"]
    if type(text) is not str or type(project) is not str or project not in PROJECTS:
        _fail("query_fields_invalid")
    try:
        encoded = text.encode("utf-8", errors="strict")
    except UnicodeError:
        _fail("query_encoding_invalid")
    if not encoded or len(encoded) > MAX_QUERY_BYTES or not text.strip():
        _fail("query_size_invalid")
    if not tokenize(text):
        _fail("query_terms_empty")
    return text, project


def _validate_candidates(candidates: Any, texts: Any, project: str, policy: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    if type(candidates) not in (list, tuple) or len(candidates) > policy["retrieval_signals"]["candidate_limit"]:
        _fail("retrieval_candidates_invalid")
    if type(texts) is not dict:
        _fail("candidate_text_map_invalid")
    validated: list[dict[str, Any]] = []
    seen: set[str] = set()
    normalized_texts: dict[str, str] = {}
    for expected_rank, candidate in enumerate(candidates, start=1):
        if type(candidate) is not dict or set(candidate) != {
                "chunk_id", "project_id", "rank", "lexical_score", "content_sha256"
        }:
            _fail("retrieval_candidate_shape_invalid")
        chunk_id = candidate["chunk_id"]
        candidate_project = candidate["project_id"]
        rank = candidate["rank"]
        score = candidate["lexical_score"]
        digest = candidate["content_sha256"]
        if (type(chunk_id) is not str or not chunk_id or chunk_id in seen
                or type(candidate_project) is not str or candidate_project not in PROJECTS
                or type(rank) is not int or rank != expected_rank
                or not _is_finite_number(score) or score < 0
                or type(digest) is not str or re.fullmatch(r"[a-f0-9]{64}", digest) is None):
            _fail("retrieval_candidate_invalid")
        content = texts.get(chunk_id)
        if type(content) is not str:
            _fail("candidate_text_missing")
        try:
            raw = content.encode("utf-8", errors="strict")
        except UnicodeError:
            _fail("candidate_text_encoding_invalid")
        if not raw or len(raw) > MAX_CANDIDATE_TEXT_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            _fail("candidate_content_integrity_invalid")
        seen.add(chunk_id)
        normalized_texts[chunk_id] = content
        validated.append(candidate)
    if set(texts) != seen:
        _fail("candidate_text_map_scope_invalid")
    ordering = [(-float(row["lexical_score"]), row["chunk_id"]) for row in validated]
    if ordering != sorted(ordering):
        _fail("retrieval_candidate_order_invalid")
    # Scope mismatch is returned as an explicit ABSTAIN decision by decide().
    if any(row["project_id"] != project for row in validated):
        return validated, normalized_texts
    return validated, normalized_texts


def decide(
    query: Any,
    candidates: Any,
    candidate_text_by_id: Any,
    *,
    policy: Any = DEFAULT_POLICY,
    thresholds: Any,
) -> dict[str, Any]:
    """Return a content-free, deterministic decision from scoped lexical evidence.

    Expected labels, IDs, categories, and answerability fields are deliberately
    not accepted in the query object. The caller's declared project scope is a
    fixture boundary, not authenticated runtime authorization.
    """
    try:
        validate_policy(policy)
        minimum_score, minimum_coverage = _validate_thresholds(thresholds, policy)
        query_text, project = _validate_query(query)
        checked_candidates, checked_texts = _validate_candidates(
            candidates, candidate_text_by_id, project, policy,
        )
    except DecisionGatewayError as exc:
        code = "INVALID_RETRIEVAL_EVIDENCE" if exc.code.startswith(("retrieval_", "candidate_")) else "INVALID_INPUT"
        return _blocked(code, signals={"validation_code": exc.code})

    base_signals: dict[str, Any] = {
        "input_valid": True,
        "candidate_count": len(checked_candidates),
        "candidate_score_distribution": [float(row["lexical_score"]) for row in checked_candidates[:5]],
        "top_lexical_score": float(checked_candidates[0]["lexical_score"]) if checked_candidates else 0.0,
        "top_score_margin": (
            float(checked_candidates[0]["lexical_score"] - checked_candidates[1]["lexical_score"])
            if len(checked_candidates) > 1 else float(checked_candidates[0]["lexical_score"])
            if checked_candidates else 0.0
        ),
        "score_semantics": "RAW_BM25_NOT_A_PROBABILITY",
        "project_scope_consistent": True,
    }
    if any(row["project_id"] != project for row in checked_candidates):
        base_signals["project_scope_consistent"] = False
        return _base_result("ABSTAIN", "PROJECT_SCOPE_MISMATCH", signals=base_signals)

    query_normalized = unicodedata.normalize("NFKC", query_text).casefold()
    other_projects = [other for other in PROJECTS if other != project]
    mentioned_other = [alias for alias in policy["project_aliases"][other_projects[0]]
                       if _alias_present(query_normalized, alias)]
    base_signals["query_scope_conflict_detected"] = bool(mentioned_other)
    if mentioned_other:
        base_signals["project_scope_consistent"] = False
        return _base_result("ABSTAIN", "QUERY_PROJECT_SCOPE_CONFLICT", signals=base_signals)

    query_terms = set(tokenize(query_text))
    candidate_terms: list[set[str]] = [set(tokenize(checked_texts[row["chunk_id"]]))
                                       for row in checked_candidates]
    support_limit = policy["retrieval_signals"]["supporting_chunk_limit"]
    top_terms = candidate_terms[:support_limit]
    union_terms = set().union(*top_terms) if top_terms else set()
    matched_terms = query_terms & union_terms
    coverage = len(matched_terms) / len(query_terms) if query_terms else 0.0
    ambiguity_languages = _matching_cues(query_text, policy, "ambiguity_cues")
    unsupported_languages = _matching_cues(query_text, policy, "unsupported_scenario_cues")
    top_score = float(checked_candidates[0]["lexical_score"]) if checked_candidates else 0.0
    evidence_sufficient = bool(
        checked_candidates and top_score >= minimum_score and coverage >= minimum_coverage
    )
    base_signals.update({
        "unique_query_term_count": len(query_terms),
        "covered_query_term_count": len(matched_terms),
        "query_term_coverage": round(coverage, 12),
        "minimum_lexical_score_threshold": minimum_score,
        "minimum_query_term_coverage_threshold": minimum_coverage,
        "evidence_sufficient": evidence_sufficient,
        "ambiguity_detected": bool(ambiguity_languages),
        "ambiguity_signal_languages": ambiguity_languages,
        "unsupported_scenario_detected": bool(unsupported_languages),
        "unsupported_scenario_signal_languages": unsupported_languages,
    })
    support = [row["chunk_id"] for row, terms in zip(checked_candidates[:support_limit], top_terms)
               if query_terms & terms]

    if ambiguity_languages:
        return _base_result("CLARIFY", "MATERIAL_AMBIGUITY", signals=base_signals, support=support)
    if unsupported_languages:
        return _base_result("ABSTAIN", "UNSUPPORTED_SCENARIO_MARKER", signals=base_signals)
    if not checked_candidates:
        return _base_result("ABSTAIN", "NO_RETRIEVAL_EVIDENCE", signals=base_signals)
    if not evidence_sufficient:
        return _base_result("ABSTAIN", "INSUFFICIENT_EVIDENCE", signals=base_signals)
    if not support:
        return _base_result("ABSTAIN", "NO_SUPPORTING_CHUNKS", signals=base_signals)
    return _base_result("ANSWER", "EVIDENCE_SUFFICIENT", signals=base_signals, support=support)
