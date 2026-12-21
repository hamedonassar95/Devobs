"""Closed canonical record contract and shared source semantics."""

from datetime import datetime, timedelta, timezone
import re

from devobs.integration_control.security import digest_payload, redact, SHA_RE

VERSION = 1
MAX_RECORDS = 10_000
MAX_INPUTS = 32
MAX_POLICY_CHECKS = 100
KINDS = ("github_actions", "noor_browser")
PROVENANCE = ("synthetic", "user_supplied")
RESULTS = ("PASS", "FAIL", "SKIPPED", "BLOCKED", "CANCELLED", "PENDING", "UNKNOWN")
BROWSERS = ("chromium", "firefox", "webkit")
NOOR_REPOSITORY = "hamedonassar95/noor-ai"
NOOR_COMPONENTS = ("startup", "avatar", "voice")
NOOR_FAILURES = {
    "startup_failed": "APPLICATION_INITIALIZATION",
    "asset_decode_failed": "ASSET_UNAVAILABLE",
    "expectation_failed": "ASSERTION_FAILURE",
    "playwright_csp_eval_error": "TEST_HARNESS_ERROR",
    "browser_incompatible": "BROWSER_COMPATIBILITY",
    "bounded_wait_expired": "TIMEOUT",
    "browser_unavailable": "ENVIRONMENT_UNAVAILABLE",
    "unclassified_failure": "UNKNOWN",
}
GITHUB_RESULTS = {
    "success": "PASS", "failure": "FAIL", "skipped": "SKIPPED", "cancelled": "CANCELLED",
    "action_required": "BLOCKED", "timed_out": "FAIL", "startup_failure": "FAIL",
}
PENDING_STATES = ("queued", "in_progress", "requested", "waiting", "pending")
CHECK_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()/,+:#-]{0,159}", re.ASCII)
REPOSITORY_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,38}/[a-z0-9_.-]{1,100}", re.ASCII)
IDENTIFIER_RE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", re.ASCII)
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}", re.ASCII)
EXECUTION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
TIME_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", re.ASCII)

LOGICAL_FIELDS = ("source_kind", "source_repository", "source_check_name", "component")
POLICY_FIELDS = LOGICAL_FIELDS + (
    "source_revision", "execution_environment", "source_run_id", "source_run_attempt", "provenance",
)
RECORD_FIELDS = set(POLICY_FIELDS) | {
    "schema_version", "evidence_id", "check_id", "execution_id", "source_job_id", "source_execution_id",
    "source_status", "source_conclusion", "source_run_status", "source_run_conclusion",
    "result", "failure_category", "evidence_summary",
    "duration_ms", "source_started_at", "observed_at",
}
NOOR_FIELDS = {
    "schema_version", "source_revision", "test_identifier", "component", "result",
    "failure_category", "evidence_summary", "browser_engine", "duration_ms",
}


class EvidenceError(ValueError):
    """A schema error with a fixed diagnostic and optional safe record position."""


def require(condition, code):
    if not condition:
        raise EvidenceError(code)


def object_fields(value, required, optional=(), *, code="invalid_fields"):
    require(type(value) is dict and set(required) <= value.keys() <= set(required) | set(optional), code)
    return value


def matches(value, pattern, limit=160):
    return isinstance(value, str) and len(value) <= limit and pattern.fullmatch(value) is not None


def integer(value, minimum=0):
    return type(value) is int and minimum <= value <= 2**63 - 1


def version(value):
    require(type(value) is int and value == VERSION, "unsupported_schema_version")


def repository(value):
    require(isinstance(value, str) and value.isascii() and len(value) <= 140, "invalid_repository")
    normalized = value.lower()
    require(matches(normalized, REPOSITORY_RE) and normalized.split("/")[1] not in (".", ".."),
            "invalid_repository")
    require(not redact(normalized)[1], "invalid_repository")
    return normalized


def safe_label(value, pattern=CHECK_RE):
    return matches(value, pattern) and value == value.strip() and "://" not in value and not redact(value)[1]


def timestamp(value):
    if value is None:
        return None
    require(matches(value, TIME_RE, 32), "invalid_timestamp")
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError) as exc:
        raise EvidenceError("invalid_timestamp") from exc


def duration(start, end):
    if start is None or end is None:
        return None
    delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    require(delta >= timedelta(0), "negative_duration")
    return delta // timedelta(milliseconds=1)


def validate_run_status(status, conclusion):
    require(all(value is None or safe_label(value, TOKEN_RE) for value in (status, conclusion)),
            "invalid_source_run_status")


def github_outcome(status, conclusion):
    if status in PENDING_STATES:
        return "PENDING", None, "job_pending"
    result = GITHUB_RESULTS.get(conclusion, "UNKNOWN") if status == "completed" else "UNKNOWN"
    category = ("TIMEOUT" if conclusion == "timed_out" else "UNKNOWN") if result == "FAIL" else None
    return result, category, "job_" + result.lower()


def validate_noor_outcome(result, category, summary):
    if result in ("PASS", "SKIPPED"):
        expected = "expected_behavior_observed" if result == "PASS" else "optional_check_skipped"
        require(category is None and summary == expected, "invalid_noor_outcome")
        return
    require(result in ("FAIL", "BLOCKED") and isinstance(summary, str) and summary in NOOR_FAILURES
            and category == NOOR_FAILURES[summary], "invalid_noor_outcome")
    if result == "BLOCKED":
        require(category in ("ENVIRONMENT_UNAVAILABLE", "UNKNOWN"), "invalid_noor_outcome")


def validate_selector(row):
    require(row["source_repository"] == repository(row["source_repository"]), "noncanonical_repository")
    require(matches(row["source_revision"], SHA_RE), "invalid_source_revision")
    require(row["provenance"] in PROVENANCE, "invalid_provenance")
    kind = row["source_kind"]
    require(kind in KINDS, "unsupported_source_kind")
    if kind == "github_actions":
        require(row["execution_environment"] == "hosted:github_actions" and row["component"] == "workflow_job",
                "invalid_github_scope")
        require(integer(row["source_run_id"], 1) and integer(row["source_run_attempt"], 1), "invalid_run_identity")
        require(safe_label(row["source_check_name"]), "invalid_check_name")
    else:
        require(row["source_repository"] == NOOR_REPOSITORY and row["component"] in NOOR_COMPONENTS
                and row["execution_environment"] in tuple(f"local:{engine}" for engine in BROWSERS),
                "invalid_noor_scope")
        require(row["source_run_id"] is None and row["source_run_attempt"] is None, "invalid_run_identity")
        require(safe_label(row["source_check_name"], IDENTIFIER_RE), "invalid_check_name")


def finalize_record(fields):
    check = {key: fields[key] for key in LOGICAL_FIELDS}
    execution = {key: fields[key] for key in POLICY_FIELDS + ("source_job_id", "source_execution_id")}
    if fields["source_kind"] == "github_actions":
        # A job ID within an attempt still identifies the same execution if its name disagrees.
        del execution["source_check_name"]
    return {
        **fields,
        "check_id": digest_payload(check),
        "execution_id": digest_payload(execution),
        "evidence_id": digest_payload(fields),
    }


def validate_fields(record):
    version(record["schema_version"])
    validate_selector(record)
    require(record["result"] in RESULTS, "invalid_result")
    elapsed = record["duration_ms"]
    require(elapsed is None or integer(elapsed), "invalid_duration")
    for key in ("source_started_at", "observed_at"):
        require(timestamp(record[key]) == record[key], "noncanonical_timestamp")
    status, conclusion = record["source_status"], record["source_conclusion"]
    run_status, run_conclusion = record["source_run_status"], record["source_run_conclusion"]
    if record["source_kind"] == "github_actions":
        validate_run_status(run_status, run_conclusion)
        require(integer(record["source_job_id"], 1) and record["source_execution_id"] is None, "invalid_job_identity")
        require(safe_label(status, TOKEN_RE) and (conclusion is None or safe_label(conclusion, TOKEN_RE)),
                "invalid_source_status")
        require(elapsed == duration(record["source_started_at"], record["observed_at"]), "invalid_duration")
        require((record["result"], record["failure_category"], record["evidence_summary"])
                == github_outcome(status, conclusion), "invalid_github_outcome")
    else:
        source_id = record["source_execution_id"]
        require(record["source_job_id"] is None and (source_id is None or safe_label(source_id, EXECUTION_RE)),
                "invalid_execution_identity")
        require(record["source_started_at"] is None and record["observed_at"] is None
                and integer(elapsed) and status == record["result"] and conclusion is None
                and run_status is None and run_conclusion is None,
                "invalid_noor_observation")
        validate_noor_outcome(record["result"], record["failure_category"], record["evidence_summary"])


def validate_record(record):
    object_fields(record, RECORD_FIELDS, code="invalid_record_fields")
    ids = ("check_id", "execution_id", "evidence_id")
    fields = {key: value for key, value in record.items() if key not in ids}
    validate_fields(fields)
    expected = finalize_record(fields)
    require(all(record[key] == expected[key] for key in ids), "identity_mismatch")
    return True
