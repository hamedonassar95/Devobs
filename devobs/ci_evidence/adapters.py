"""Pure adapters for pre-obtained Actions metadata and NOOR v1 observations."""

from .models import (
    EvidenceError, KINDS, MAX_RECORDS, NOOR_FIELDS, NOOR_REPOSITORY, PROVENANCE, VERSION,
    duration, finalize_record, github_outcome, integer, object_fields, repository, require,
    timestamp, validate_fields, validate_noor_outcome, validate_run_status, validate_selector, version,
)


def _record(kind, provenance, **fields):
    row = dict(schema_version=VERSION, source_kind=kind, provenance=provenance, **fields)
    validate_fields(row)
    return finalize_record(row)


def _github_job(job, scope, run_status, run_conclusion):
    require(isinstance(job, dict), "invalid_job")
    for source, canonical in (("run_id", "source_run_id"), ("run_attempt", "source_run_attempt"),
                              ("head_sha", "source_revision")):
        value = job.get(source, scope[canonical])
        require(type(value) is type(scope[canonical]) and value == scope[canonical], "job_scope_mismatch")
    start = timestamp(job.get("started_at"))
    end = timestamp(job.get("completed_at"))
    status, conclusion = job.get("status"), job.get("conclusion")
    require(isinstance(status, str) and (conclusion is None or isinstance(conclusion, str)),
            "invalid_source_status")
    result, category, summary = github_outcome(status, conclusion)
    return _record(
        "github_actions", scope["provenance"],
        **{key: value for key, value in scope.items() if key != "provenance"},
        source_job_id=job.get("id"), source_execution_id=None, source_check_name=job.get("name"),
        component="workflow_job", execution_environment="hosted:github_actions",
        source_status=status, source_conclusion=conclusion, source_run_status=run_status,
        source_run_conclusion=run_conclusion, result=result, failure_category=category,
        evidence_summary=summary, duration_ms=duration(start, end), source_started_at=start, observed_at=end,
    )


def _github(payload, provenance):
    object_fields(payload, {"run", "jobs"}, code="invalid_github_payload")
    run, page = payload["run"], payload["jobs"]
    require(isinstance(run, dict) and isinstance(run.get("repository"), dict), "invalid_run")
    require(isinstance(page, dict) and isinstance(page.get("jobs"), list), "invalid_job_list")
    jobs = page["jobs"]
    total = page.get("total_count")
    require(integer(total, 1) and len(jobs) <= MAX_RECORDS, "invalid_job_count")
    scope = {
        "source_repository": repository(run["repository"].get("full_name")),
        "source_revision": run.get("head_sha"),
        "source_run_id": run.get("id"),
        "source_run_attempt": run.get("run_attempt"),
        "provenance": provenance,
    }
    # Validate the run first, including when the supplied page is empty.
    validate_selector(dict(scope, source_kind="github_actions", component="workflow_job",
                           execution_environment="hosted:github_actions", source_check_name="Run"))
    run_status, run_conclusion = run.get("status"), run.get("conclusion")
    validate_run_status(run_status, run_conclusion)
    records = _map_items(jobs, "jobs", lambda job: _github_job(job, scope, run_status, run_conclusion))
    diagnostics = []
    observed_jobs = len({record["source_job_id"] for record in records})
    require(observed_jobs <= total, "invalid_job_count")
    if observed_jobs < total:
        diagnostics.append(dict(scope, code="partial_github_jobs", expected=total, observed=observed_jobs))
    return records, diagnostics


def _noor_record(row, provenance, execution):
    object_fields(row, NOOR_FIELDS, code="invalid_noor_fields")
    version(row["schema_version"])
    require(isinstance(row["browser_engine"], str), "invalid_browser")
    validate_noor_outcome(row["result"], row["failure_category"], row["evidence_summary"])
    return _record(
        "noor_browser", provenance, source_repository=NOOR_REPOSITORY,
        source_revision=row["source_revision"], source_run_id=None, source_run_attempt=None,
        source_job_id=None, source_execution_id=execution, source_check_name=row["test_identifier"],
        component=row["component"], execution_environment="local:" + row["browser_engine"],
        source_status=row["result"], source_conclusion=None, source_run_status=None,
        source_run_conclusion=None, result=row["result"],
        failure_category=row["failure_category"], evidence_summary=row["evidence_summary"],
        duration_ms=row["duration_ms"], source_started_at=None, observed_at=None,
    )


def _noor(payload, provenance):
    object_fields(payload, {"records"}, {"classifications", "execution_id"}, code="invalid_noor_payload")
    rows = payload["records"]
    require(isinstance(rows, list) and 0 < len(rows) <= MAX_RECORDS, "invalid_record_count")
    return _map_items(rows, "records", lambda row: _noor_record(row, provenance, payload.get("execution_id"))), []


def _map_items(rows, label, convert):
    result = []
    for index, row in enumerate(rows):
        try:
            result.append(convert(row))
        except EvidenceError as exc:
            raise EvidenceError(f"{label}[{index}]: {exc}") from exc
    return result


def normalize(source_kind, source_payload, *, provenance="user_supplied"):
    """Reject an invalid batch as a unit and return a deterministic local interchange document."""
    require(source_kind in KINDS, "unsupported_source_kind")
    require(provenance in PROVENANCE, "invalid_provenance")
    convert = _github if source_kind == "github_actions" else _noor
    records, diagnostics = convert(source_payload, provenance)
    distinct = {row["evidence_id"]: row for row in records}
    return {
        "schema_version": VERSION,
        "records": [distinct[key] for key in sorted(distinct)],
        "diagnostics": diagnostics,
    }
