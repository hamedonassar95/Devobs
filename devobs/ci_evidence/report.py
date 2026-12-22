"""Execution aggregation, scope-bound assessment, and deterministic reporting."""

from collections import Counter, defaultdict

from devobs.integration_control.security import canonical_json

from .models import (
    EvidenceError, MAX_INPUTS, MAX_POLICY_CHECKS, MAX_RECORDS, POLICY_FIELDS, RESULTS, VERSION,
    integer, object_fields, require, validate_record, validate_selector, version,
)

DIAGNOSTIC_FIELDS = {
    "code", "source_repository", "source_revision", "source_run_id", "source_run_attempt",
    "provenance", "expected", "observed",
}
DISTRIBUTION = (*RESULTS, "CONFLICT")
LIMITATIONS = (
    "All supplied source claims are unauthenticated.",
    "A workflow job count does not establish an individual test count.",
    "Assessment is advisory and grants no merge or deployment authority.",
)
GROUPS = {
    "repository": ("source_repository",),
    "revision": ("source_repository", "source_revision"),
    "workflow_run": ("source_repository", "source_revision", "source_run_id", "source_run_attempt"),
    "environment": ("execution_environment",),
    "component": ("component",),
    "result": ("result",),
}


def _validate_diagnostic(row):
    object_fields(row, DIAGNOSTIC_FIELDS, code="invalid_diagnostic")
    require(row["code"] == "partial_github_jobs" and integer(row["observed"]) and
            integer(row["expected"], 1) and row["observed"] < row["expected"], "invalid_diagnostic")
    validate_selector(dict(row, source_kind="github_actions", source_check_name="Run",
                           component="workflow_job", execution_environment="hosted:github_actions"))


def combine(batches):
    """Validate the interchange documents and retain every distinct observation."""
    require(isinstance(batches, list) and 0 < len(batches) <= MAX_INPUTS, "invalid_batch_count")
    records, diagnostics = {}, {}
    count = 0
    for index, batch in enumerate(batches):
        try:
            object_fields(batch, {"schema_version", "records", "diagnostics"}, code="invalid_batch")
            version(batch["schema_version"])
            rows, issues = batch["records"], batch["diagnostics"]
            require(isinstance(rows, list) and isinstance(issues, list), "invalid_batch")
            require(rows or issues, "empty_batch")
            count += len(rows) + len(issues)
            require(count <= MAX_RECORDS, "too_many_records")
            for row in rows:
                validate_record(row)
                records[row["evidence_id"]] = row.copy()
            for issue in issues:
                _validate_diagnostic(issue)
                diagnostics[canonical_json(issue)] = issue.copy()
        except EvidenceError as exc:
            raise EvidenceError(f"batches[{index}]: {exc}") from exc
    return {
        "schema_version": VERSION,
        "records": [records[key] for key in sorted(records)],
        "diagnostics": [diagnostics[key] for key in sorted(diagnostics)],
    }


def _selector(row):
    return tuple(row[key] for key in POLICY_FIELDS)


def validate_policy(policy):
    """Validate the required-check policy without reading or collecting evidence."""
    if policy is None:
        return []
    object_fields(policy, {"schema_version", "required_checks"}, code="invalid_policy")
    version(policy["schema_version"])
    checks = policy["required_checks"]
    require(isinstance(checks, list) and len(checks) <= MAX_POLICY_CHECKS, "invalid_required_checks")
    seen = {}
    for check in checks:
        object_fields(check, POLICY_FIELDS, code="invalid_required_check")
        validate_selector(check)
        selector = _selector(check)
        require(selector not in seen, "duplicate_required_check")
        seen[selector] = check.copy()
    return sorted(seen.values(), key=canonical_json)


def _assessment(policy, executions, diagnostics):
    checks = validate_policy(policy)
    indexed = defaultdict(set)
    for variants, outcome in executions:
        for row in variants:
            indexed[_selector(row)].add(outcome)
    details = []
    for check in checks:
        outcomes = indexed[_selector(check)]
        status = ("FAIL" if "FAIL" in outcomes else "PASS" if outcomes == {"PASS"}
                  else "INCOMPLETE" if outcomes else "MISSING")
        details.append(dict(check=check, status=status))
    missing = [row["check"] for row in details if row["status"] == "MISSING"]
    states = {row["status"] for row in details}
    diagnostic_scope = ("source_repository", "source_revision", "source_run_id", "source_run_attempt", "provenance")
    partial_runs = {tuple(row[key] for key in diagnostic_scope) for row in diagnostics}
    required_partial = any(tuple(check[key] for key in diagnostic_scope) in partial_runs for check in checks)
    decision = ("UNKNOWN" if not states else "FAIL" if "FAIL" in states
                else "PASS" if states == {"PASS"} and not required_partial else "INCOMPLETE")
    return decision, details, missing


def execution_outcome(variants):
    """Apply the canonical outcome rule to observations of one execution."""
    outcomes = {row["result"] for row in variants}
    names = {row["check_id"] for row in variants}
    conclusions = {row["source_conclusion"] for row in variants if row["source_conclusion"] is not None}
    return variants[0]["result"] if len(outcomes) == len(names) == 1 and len(conclusions) <= 1 else "CONFLICT"


def summarize(batches, policy=None):
    """Count executions separately from observations and keep all conflict variants."""
    combined = combine(batches)
    rows, diagnostics = combined["records"], combined["diagnostics"]
    by_execution = defaultdict(list)
    for row in rows:
        by_execution[row["execution_id"]].append(row)
    counts = Counter()
    units = Counter()
    failures = Counter()
    grouped = {group: defaultdict(Counter) for group in GROUPS}
    executions, conflicts = [], []
    for execution, variants in sorted(by_execution.items()):
        first = variants[0]
        outcome = execution_outcome(variants)
        if outcome == "CONFLICT":
            conflicts.append({
                "execution_id": execution,
                "variants": [{key: row[key] for key in ("evidence_id", "check_id", "result", "source_conclusion")}
                             for row in variants],
            })
        elif outcome == "FAIL":
            categories = {row["failure_category"] for row in variants}
            failures[next(iter(categories)) if len(categories) == 1 else "UNKNOWN"] += 1
        counts[outcome] += 1
        units["workflow_job" if first["source_kind"] == "github_actions" else "browser_observation"] += 1
        for group, fields in GROUPS.items():
            if group == "workflow_run" and first["source_run_id"] is None:
                continue
            value = tuple(outcome if field == "result" else first[field] for field in fields)
            grouped[group][value][outcome] += 1
        executions.append((variants, outcome))
    assessment, details, missing = _assessment(policy, executions, diagnostics)
    return {
        "schema_version": VERSION,
        "source_repositories": sorted({row["source_repository"] for row in (*rows, *diagnostics)}),
        "source_revisions": sorted({row["source_revision"] for row in (*rows, *diagnostics)}),
        "evidence_record_count": len(rows),
        "execution_count": len(executions),
        "evidence_unit_counts": {unit: units[unit] for unit in ("workflow_job", "browser_observation")},
        "result_counts": {result: counts[result] for result in DISTRIBUTION},
        "groups": {
            group: [{"scope": dict(zip(GROUPS[group], key)), "result_counts": dict(sorted(count.items()))}
                    for key, count in sorted(items.items())]
            for group, items in grouped.items()
        },
        "quality_assessment": assessment,
        "required_checks": details,
        "missing_required_checks": missing,
        "conflicts": conflicts,
        "diagnostics": diagnostics,
        "failure_categories": dict(sorted(failures.items())),
        "provenance_summary": {
            "authentication": "unverified",
            "counts": dict(sorted(Counter(row["provenance"] for row in rows).items())),
        },
        "limitations": list(LIMITATIONS),
    }


def _literal(value):
    # Scope fields are validated, but also render defensively if called directly.
    escaped = str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    escaped = escaped.replace(chr(96), "&#96;")
    return chr(96) + " ".join(escaped.split()) + chr(96)


def render_markdown(report):
    """Render only canonical scope labels, fixed vocabulary, and derived counts."""
    lines = [
        "# CI evidence", "", "## Summary", "",
        f"- Advisory assessment {_literal(report['quality_assessment'])}",
        f"- Canonical records {report['evidence_record_count']}",
        f"- Distinct executions {report['execution_count']}",
    ]
    sections = [
        ("Repositories and revisions", [
            ", ".join(map(_literal, report[key])) or "None" for key in ("source_repositories", "source_revisions")
        ]),
        ("Evidence units", [f"{_literal(key)} {value}" for key, value in report["evidence_unit_counts"].items()]),
        ("Result distribution", [f"{key} {value}" for key, value in report["result_counts"].items()]),
        ("Required checks", [
            ", ".join(_literal(item["check"][key]) for key in POLICY_FIELDS) + f" {_literal(item['status'])}"
            for item in report["required_checks"]
        ]),
        ("Missing evidence", [
            f"{_literal(check['source_repository'])} {_literal(check['source_check_name'])}"
            for check in report["missing_required_checks"]
        ] + [
            f"{_literal(item['code'])} in {_literal(item['source_repository'])}, "
            f"run {item['source_run_id']} attempt {item['source_run_attempt']}, "
            f"observed {item['observed']} of {item['expected']}"
            for item in report["diagnostics"]
        ]),
        ("Conflicts", [
            f"{_literal(item['execution_id'])} " + ", ".join(
                f"{_literal(variant['result'])} / {_literal(variant['source_conclusion'])} "
                f"({_literal(variant['evidence_id'])})"
                for variant in item["variants"]
            )
            for item in report["conflicts"]
        ]),
        ("Advisory failure categories", [f"{key} {value}" for key, value in report["failure_categories"].items()]),
        ("Source provenance", [
            f"Authentication {_literal(report['provenance_summary']['authentication'])}",
            *(f"{key} {value}" for key, value in report["provenance_summary"]["counts"].items()),
        ]),
        ("Limitations", report["limitations"]),
    ]
    for title, items in sections:
        lines.extend(["", f"## {title}", "", *(f"- {item}" for item in items or ["None"])])
    return "\n".join(lines) + "\n"
