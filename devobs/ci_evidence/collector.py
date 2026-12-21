"""On-demand, explicitly scoped collection of public Actions observations."""

from time import monotonic

from scripts.ci_failure_intelligence import (
    ACTIONS_METADATA_MAX_PAGES, ACTIONS_METADATA_MAX_TIMEOUT, ACTIONS_METADATA_PAGE_SIZE, ActionsMetadataError,
)

from .adapters import normalize
from .models import (
    EvidenceError, SHA_RE, integer, matches, object_fields, repository, safe_label, validate_run_status, version,
)
from .report import render_markdown, summarize, validate_policy

# Restricted to the intersection of the portfolio and verified console public targets.
# Repository names here are eligibility, not consent for a request.
PUBLIC_ELIGIBLE = frozenset({"hamedonassar95/devobs", "hamedonassar95/ops", "hamedonassar95/devobs-saas"})
TIME_BUDGET = 20
PROVIDER_CODES = frozenset({
    "rate_limited", "timeout", "authorization_denied", "not_available", "redirect_rejected",
    "provider_unavailable", "malformed_response", "response_too_large", "invalid_metadata_request",
})
JOB_FIELDS = ("id", "run_id", "run_attempt", "head_sha", "name", "status", "conclusion",
              "started_at", "completed_at")


class CollectionIssue(ValueError):
    def __init__(self, status, code):
        self.status = status
        super().__init__(code)


def _request(value, result):
    object_fields(value, {"schema_version", "repository", "workflow_run_id"},
                  {"collection_policy", "requested_attempt", "required_check_policy"}, code="invalid_collection_request")
    version(value["schema_version"])
    repo = repository(value["repository"])
    run, attempt = value["workflow_run_id"], value.get("requested_attempt")
    if not integer(run, 1) or not (attempt is None or integer(attempt, 1)):
        raise EvidenceError("invalid_run_identity")
    result.update(repository=repo, workflow_run_id=run, requested_attempt=attempt)
    policy = value.get("collection_policy")
    if policy is None:
        raise CollectionIssue("DENIED", "collection_policy_required")
    object_fields(policy, {"schema_version", "enabled", "repositories"}, code="invalid_collection_policy")
    version(policy["schema_version"])
    names = policy["repositories"]
    if type(policy["enabled"]) is not bool or not isinstance(names, list) or len(names) > len(PUBLIC_ELIGIBLE):
        raise EvidenceError("invalid_collection_policy")
    allowed = {repository(name) for name in names}
    if not policy["enabled"]:
        raise CollectionIssue("DENIED", "collection_disabled")
    if repo not in allowed or not allowed <= PUBLIC_ELIGIBLE:
        raise CollectionIssue("DENIED", "repository_not_authorized")
    checks = value.get("required_check_policy")
    required = validate_policy(checks)
    return repo, run, attempt, checks, bool(required)


def _run_metadata(payload, repo, run_id, attempt):
    if not isinstance(payload, dict) or not isinstance(payload.get("repository"), dict):
        raise CollectionIssue("PARTIAL", "malformed_run_metadata")
    owner = payload["repository"]
    if owner.get("private") is not False:
        raise CollectionIssue("DENIED", "public_visibility_unverified")
    try:
        actual_repo = repository(owner.get("full_name"))
    except EvidenceError as exc:
        raise CollectionIssue("PARTIAL", "run_identity_mismatch") from exc
    if actual_repo != repo or not integer(payload.get("id"), 1) or payload["id"] != run_id:
        raise CollectionIssue("PARTIAL", "run_identity_mismatch")
    if not matches(payload.get("head_sha"), SHA_RE):
        raise CollectionIssue("PARTIAL", "missing_source_revision")
    if not integer(payload.get("run_attempt"), 1):
        raise CollectionIssue("PARTIAL", "missing_run_attempt")
    if attempt is not None and payload["run_attempt"] != attempt:
        raise CollectionIssue("PARTIAL", "run_identity_mismatch")
    try:
        validate_run_status(payload.get("status"), payload.get("conclusion"))
    except EvidenceError as exc:
        raise CollectionIssue("PARTIAL", "malformed_run_metadata") from exc
    return {
        "repository": {"full_name": actual_repo}, "id": run_id, "head_sha": payload["head_sha"],
        "run_attempt": payload["run_attempt"], "name": payload["name"] if safe_label(payload.get("name")) else None,
        "status": payload.get("status"), "conclusion": payload.get("conclusion"),
    }


def _page(payload, run, expected, previous):
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise CollectionIssue("PARTIAL", "malformed_job_page")
    total, rows = payload.get("total_count"), payload["jobs"]
    if not integer(total) or len(rows) > ACTIONS_METADATA_PAGE_SIZE:
        raise CollectionIssue("PARTIAL", "unconfirmed_job_count")
    if expected is not None and expected != total:
        raise CollectionIssue("PARTIAL", "job_count_changed")
    accepted = {}
    for row in rows:
        if not isinstance(row, dict) or not integer(row.get("id"), 1):
            raise CollectionIssue("PARTIAL", "malformed_job_page")
        if (not integer(row.get("run_id"), 1) or not integer(row.get("run_attempt"), 1)
                or (row["run_id"], row["run_attempt"], row.get("head_sha"))
                != (run["id"], run["run_attempt"], run["head_sha"])):
            raise CollectionIssue("PARTIAL", "job_identity_mismatch")
        clean = {key: row[key] for key in JOB_FIELDS if key in row}
        prior = accepted.get(clean["id"], previous.get(clean["id"]))
        if prior is not None and clean != prior:
            raise CollectionIssue("PARTIAL", "job_metadata_changed")
        accepted[clean["id"]] = clean
    if len(previous.keys() | accepted.keys()) > total:
        raise CollectionIssue("PARTIAL", "job_count_changed")
    return total, accepted


def _timeout(deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ActionsMetadataError("timeout")
    return min(remaining, ACTIONS_METADATA_MAX_TIMEOUT)


def _read_provider(method, deadline, *args, **kwargs):
    result = method(*args, **kwargs, metadata_timeout=_timeout(deadline))
    _timeout(deadline)
    return result


def collect(request, provider, *, origin="synthetic"):
    """Collect one run through the supplied read-only Actions metadata interface."""
    if origin not in ("synthetic", "provider_observed"):
        raise ValueError("invalid_provider_origin")
    result = {
        "schema_version": 1, "repository": None, "workflow_run_id": None, "requested_attempt": None,
        "source_revision": None, "observed_attempt": None, "workflow_name": None,
        "collection_status": "INVALID", "evidence_records": [], "diagnostics": [],
        "completeness": {"pages_read": 0, "expected_jobs": None, "collected_jobs": 0},
        "provenance": {"origin": "not_observed", "authentication": "unverified"},
        "quality_assessment": "UNKNOWN", "report": None,
        "limitations": ["Counts describe jobs.", "Assessment grants no release authority."],
    }
    try:
        repo, run_id, attempt, policy, has_checks = _request(request, result)
    except EvidenceError as exc:
        result["diagnostics"].append(str(exc))
        return result
    except CollectionIssue as exc:
        result.update(collection_status=exc.status, diagnostics=[str(exc)])
        return result

    result["quality_assessment"] = "INCOMPLETE" if has_checks else "UNKNOWN"
    deadline = monotonic() + TIME_BUDGET
    jobs, expected, run = {}, None, None
    completeness = result["completeness"]
    status, diagnostic = "COMPLETE", None
    try:
        payload = _read_provider(provider.get_workflow_run, deadline, repo, run_id, attempt=attempt)
        run = _run_metadata(payload, repo, run_id, attempt)
        result.update(source_revision=run["head_sha"], observed_attempt=run["run_attempt"], workflow_name=run["name"],
                      provenance={"origin": origin, "authentication": "unverified"})
        for page in range(1, ACTIONS_METADATA_MAX_PAGES + 1):
            payload = _read_provider(
                provider.get_jobs_for_run, deadline, repo, run_id, attempt=run["run_attempt"], page=page,
            )
            completeness["pages_read"] += 1
            expected, accepted = _page(payload, run, expected, jobs)
            completeness["expected_jobs"] = expected
            if not expected:
                raise CollectionIssue("PARTIAL", "empty_jobs")
            if not accepted.keys() - jobs.keys():
                raise CollectionIssue("PARTIAL", "incomplete_pagination")
            jobs.update(accepted)
            if len(jobs) == expected:
                break
        else:
            status, diagnostic = "PARTIAL", "page_limit"
        try:
            payload = _read_provider(provider.get_workflow_run, deadline, repo, run_id, attempt=attempt)
            final = _run_metadata(payload, repo, run_id, attempt)
        except CollectionIssue as exc:
            raise CollectionIssue("PARTIAL", "run_consistency_unconfirmed") from exc
        if final != run:
            raise CollectionIssue("PARTIAL", "run_changed")
        if status == "COMPLETE" and run["status"] != "completed":
            raise CollectionIssue("PARTIAL", "run_not_complete")
    except CollectionIssue as exc:
        status, diagnostic = exc.status, str(exc)
    except ActionsMetadataError as exc:
        diagnostic = str(exc) if str(exc) in PROVIDER_CODES else "provider_unavailable"
        status = ("PARTIAL" if jobs or diagnostic == "malformed_response"
                  else "DENIED" if diagnostic == "authorization_denied" else "UNAVAILABLE")

    if jobs:
        try:
            batch = normalize("github_actions", {"run": run, "jobs": {
                "total_count": expected, "jobs": list(jobs.values()),
            }}, provenance="synthetic" if origin == "synthetic" else "user_supplied")
            report = summarize([batch], policy)
        except EvidenceError:
            status, diagnostic = "PARTIAL", "invalid_canonical_metadata"
        else:
            if status != "COMPLETE":
                report["limitations"].append("Collection completeness was not established.")
                if report["quality_assessment"] == "PASS":
                    report["quality_assessment"] = "INCOMPLETE"
            result.update(evidence_records=batch["records"], report=report,
                          quality_assessment=report["quality_assessment"])
            completeness["collected_jobs"] = len(batch["records"])
    result.update(collection_status=status, diagnostics=[] if diagnostic is None else [diagnostic])
    return result


def render_collection_markdown(result):
    lines = [
        "# CI evidence collection", "",
        f"- Collection status: {result['collection_status']}",
        f"- Advisory assessment: {result['quality_assessment']}",
        f"- Repository: {result['repository'] or 'unavailable'}",
        f"- Run: {result['workflow_run_id']}, observed attempt: {result['observed_attempt']}",
        f"- Revision: {result['source_revision'] or 'unavailable'}",
        f"- Provenance: {result['provenance']['origin']}",
        f"- Diagnostics: {', '.join(result['diagnostics']) or 'none'}",
        f"- Job coverage: {result['completeness']['collected_jobs']} of "
        f"{result['completeness']['expected_jobs'] if result['completeness']['expected_jobs'] is not None else 'unknown'}",
    ]
    if result["report"] is not None:
        lines.extend(["", render_markdown(result["report"]).rstrip()])
    return "\n".join(lines) + "\n"
