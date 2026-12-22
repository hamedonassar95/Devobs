"""Snapshot identity and bounded adapters for existing evidence formats."""

from datetime import datetime, timezone

from devobs.integration_control.security import SHA_RE, digest_payload

from ..models import integer, matches, object_fields, repository, require, safe_label, timestamp, version
from ..report import combine, summarize, validate_policy

SCOPE = ("source_repository", "source_revision", "source_run_id", "source_run_attempt",
         "source_kind", "execution_environment")
ORIGINS = ("synthetic", "imported", "provider_observed", "not_observed")
COLLECTION_FIELDS = {
    "schema_version", "repository", "workflow_run_id", "requested_attempt", "source_revision",
    "observed_attempt", "workflow_name", "collection_status", "evidence_records", "diagnostics",
    "completeness", "provenance", "quality_assessment", "report", "limitations",
}
PARTIAL = "Collection completeness was not established."


def time_key(value):
    return datetime.fromisoformat(value).isoformat(timespec="microseconds") if value is not None else None


def _scope(row):
    return {key: row[key] for key in SCOPE}


def _normalized(document, workflow_name):
    batch = combine([document])
    rows, diagnostics = batch["records"], batch["diagnostics"]
    sources = rows + [dict(issue, source_kind="github_actions", execution_environment="hosted:github_actions")
                      for issue in diagnostics]
    scope = _scope(sources[0])
    original = sources[0]["provenance"]
    require(all(_scope(row) == scope and row["provenance"] == original for row in sources),
            "mixed_snapshot_scope")
    require(workflow_name is None or scope["source_kind"] == "github_actions", "workflow_not_applicable")
    source_ids = {row["source_execution_id"] for row in rows}
    require(len(source_ids) <= 1, "mixed_source_executions")
    return batch, {
        **scope, "workflow_name": workflow_name, "source_execution_id": next(iter(source_ids), None),
        "requested_attempt": None, "collection_status": "NOT_COLLECTED", "collection_diagnostics": [],
        "completeness": None, "provenance": {"origin": "synthetic" if original == "synthetic" else "imported",
                                            "authentication": "unverified"},
    }


def _collection(document, workflow_name):
    require(workflow_name is None, "collection_workflow_is_source_provided")
    object_fields(document, COLLECTION_FIELDS, code="invalid_collection")
    version(document["schema_version"])
    repo, revision, name = (document[key] for key in ("repository", "source_revision", "workflow_name"))
    require(repo is None or repo == repository(repo), "invalid_repository")
    require(revision is None or matches(revision, SHA_RE), "invalid_source_revision")
    require(name is None or safe_label(name), "invalid_workflow_name")
    run, requested, attempt = (document[key] for key in ("workflow_run_id", "requested_attempt", "observed_attempt"))
    require(all(value is None or integer(value, 1) for value in (run, requested, attempt)), "invalid_run_identity")
    require(requested is None or attempt is None or requested == attempt, "attempt_mismatch")
    status = document["collection_status"]
    require(status in ("COMPLETE", "PARTIAL", "UNAVAILABLE", "DENIED", "INVALID"), "invalid_collection_status")
    provenance = object_fields(document["provenance"], {"origin", "authentication"}, code="invalid_provenance")
    origin = provenance["origin"]
    require(origin in ("synthetic", "provider_observed", "not_observed")
            and provenance["authentication"] == "unverified", "invalid_provenance")
    require((revision is not None and name is not None and attempt is not None and run is not None)
            if origin != "not_observed" else revision is None and name is None and attempt is None,
            "invalid_collection_scope")
    codes = document["diagnostics"]
    require(isinstance(codes, list) and len(codes) <= 8 and all(
        safe_label(code) and len(code) <= 64 and code.replace("_", "").isalpha() and code.islower() for code in codes
    ), "invalid_collection_diagnostic")
    require(document["limitations"] == ["Counts describe jobs.", "Assessment grants no release authority."],
            "invalid_collection_limitations")
    counts = object_fields(document["completeness"], {"pages_read", "expected_jobs", "collected_jobs"},
                           code="invalid_collection_counts")
    pages, expected, count = (counts[key] for key in ("pages_read", "expected_jobs", "collected_jobs"))
    rows, report = document["evidence_records"], document["report"]
    require(integer(pages) and pages <= 4 and integer(count) and count <= 80 and isinstance(rows, list)
            and len(rows) == count and (expected is None or integer(expected) and expected >= count),
            "invalid_collection_counts")
    metadata = dict(source_repository=repo, source_revision=revision, source_run_id=run,
                    source_run_attempt=attempt, source_kind="github_actions", execution_environment="hosted:github_actions",
                    workflow_name=name, source_execution_id=None, requested_attempt=requested, collection_status=status,
                    collection_diagnostics=sorted(set(codes)), completeness=counts.copy(), provenance=provenance.copy())
    if not rows:
        require(report is None and status != "COMPLETE" and document["quality_assessment"] in ("INCOMPLETE", "UNKNOWN"),
                "invalid_empty_collection")
        return {"records": [], "diagnostics": []}, metadata, None
    require(status in ("COMPLETE", "PARTIAL") and origin != "not_observed" and type(report) is dict
            and "diagnostics" in report and "required_checks" in report, "invalid_collection_report")
    batch, derived_scope = _normalized({"schema_version": 1, "records": rows,
                                        "diagnostics": report["diagnostics"]}, name)
    require(_scope(metadata) == _scope(derived_scope) and len(batch["records"]) == count and
            derived_scope["provenance"]["origin"] == ("synthetic" if origin == "synthetic" else "imported"),
            "collection_scope_mismatch")
    require(expected is not None and all(issue["expected"] == expected and issue["observed"] == count
            for issue in batch["diagnostics"]) and (expected == count) == (not batch["diagnostics"]),
            "collection_count_mismatch")
    require(status != "COMPLETE" or (expected == count and not codes and
            all(row["source_run_status"] == "completed" for row in rows)), "invalid_complete_collection")
    details = report["required_checks"]
    require(isinstance(details, list), "invalid_collection_report")
    for detail in details:
        object_fields(detail, {"check", "status"}, code="invalid_collection_report")
    return batch, metadata, {"schema_version": 1, "required_checks": [item["check"] for item in details]}


def make_snapshot(document, *, policy=None, workflow_name=None, imported_at=None):
    """Validate and minimize a normalized batch or collector result."""
    require(type(document) is dict, "invalid_history_document")
    require(workflow_name is None or safe_label(workflow_name), "invalid_workflow_name")
    collected = "collection_status" in document
    if collected:
        batch, metadata, recorded = _collection(document, workflow_name)
        if recorded is not None:
            require(policy is None or validate_policy(policy) == validate_policy(recorded),
                    "collection_policy_mismatch")
            policy = recorded if recorded["required_checks"] else policy
    else:
        batch, metadata = _normalized(document, workflow_name)
    rows, diagnostics = batch["records"], batch["diagnostics"]
    checks = validate_policy(policy)
    if not collected:
        require(all(_scope(check) == _scope(metadata) and check["provenance"] ==
                    ("synthetic" if metadata["provenance"]["origin"] == "synthetic" else "user_supplied")
                    for check in checks), "policy_scope_mismatch")
    policy = {"schema_version": 1, "required_checks": checks} if policy is not None else None
    assessment = {"quality_assessment": "UNKNOWN", "required_checks": [], "missing_required_checks": []}
    conflicts = []
    if rows or diagnostics:
        derived = summarize([batch], policy)
        if collected:
            if metadata["collection_status"] != "COMPLETE":
                derived["limitations"].append(PARTIAL)
                if derived["quality_assessment"] == "PASS":
                    derived["quality_assessment"] = "INCOMPLETE"
            require(derived == document["report"] and derived["quality_assessment"] == document["quality_assessment"],
                    "collection_report_mismatch")
        assessment = {key: derived[key] for key in assessment}
        conflicts = derived["conflicts"]
    elif collected:
        assessment["quality_assessment"] = document["quality_assessment"]
    times = [row["observed_at"] for row in rows]
    observed = max(times, key=time_key) if times and None not in times else None
    limits = ["Source claims remain unauthenticated.", "Missing source identities remain unknown."]
    if collected and not rows and policy is None:
        limits.append("The collector did not retain a required-check policy.")
    snapshot = {"schema_version": 1, **metadata, "observed_at": observed, "evidence_records": rows,
                "diagnostics": diagnostics, "required_check_policy": policy, "quality_assessment": assessment,
                "conflicts": conflicts,
                "limitations": limits}
    imported = datetime.now(timezone.utc).isoformat() if imported_at is None else imported_at
    return {**snapshot, "snapshot_id": digest_payload(snapshot), "imported_at": timestamp(imported)}
