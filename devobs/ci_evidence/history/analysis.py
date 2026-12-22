"""Deterministic revision comparisons and advisory historical trends."""

from collections import Counter, defaultdict

from devobs.integration_control.security import digest_payload

from ..models import LOGICAL_FIELDS, RESULTS, require
from ..report import execution_outcome
from .models import SCOPE, time_key

TRANSITIONS = {
    ("PASS", "FAIL"): "REGRESSION",
    ("FAIL", "PASS"): "RECOVERY",
    ("PASS", "SKIPPED"): "COVERAGE_LOSS",
    ("PASS", "BLOCKED"): "EVIDENCE_LOSS",
    ("FAIL", "FAIL"): "PERSISTENT_FAILURE",
    ("PASS", "PASS"): "STABLE_PASS",
}
COUNTS = (*TRANSITIONS.values(), "MISSING", "NEW", "CONFLICT", "INCOMPARABLE", "INCOMPLETE", "SAME_EXECUTION")
POLICY_SCOPE = LOGICAL_FIELDS + ("execution_environment", "provenance")
SCOPE_FIELDS = ("source_repository", "source_kind", "execution_environment")
ACKNOWLEDGEMENT = "Advisory observation changes do not establish root cause, flakiness, or release authority."


def _policy_shape(snapshot):
    policy = snapshot["required_check_policy"]
    if policy is None:
        return None
    return tuple(sorted(tuple(check[key] for key in POLICY_SCOPE) for check in policy["required_checks"]))


def _scope(snapshot):
    return {key: snapshot[key] for key in SCOPE_FIELDS} | {
        "origin": snapshot["provenance"]["origin"], "workflow_name": snapshot["workflow_name"],
        "policy_scope_id": digest_payload(_policy_shape(snapshot)),
    }


def _group_scope(snapshot):
    scope = _scope(snapshot)
    if scope["workflow_name"] is None and snapshot["source_kind"] == "github_actions":
        scope["source_run_id"] = snapshot["source_run_id"]
    return scope


def _ref(snapshot, conflicts):
    return {key: snapshot[key] for key in ("snapshot_id", "source_repository", "source_revision", "source_run_id",
            "source_run_attempt", "source_execution_id", "observed_at", "collection_status", "provenance")} | {
                "recorded_assessment": snapshot["quality_assessment"]["quality_assessment"],
                "required_check_policy_id": digest_payload(snapshot["required_check_policy"]),
                "historical_conflict": any(row["execution_id"] in conflicts for row in snapshot["evidence_records"]),
            }


def _index(snapshot, conflicts):
    executions, checks = defaultdict(list), defaultdict(list)
    for row in snapshot["evidence_records"]:
        executions[row["execution_id"]].append(row)
    for eid, variants in executions.items():
        outcome = "CONFLICT" if eid in conflicts else execution_outcome(variants)
        by_check = {row["check_id"]: row for row in variants}
        for check_id, row in by_check.items():
            checks[check_id].append((row, outcome))
    for check in (snapshot["required_check_policy"] or {}).get("required_checks", []):
        if any(check[field] != snapshot[field] for field in SCOPE):
            continue
        row = dict(check, execution_id=None)
        check_id = digest_payload({key: check[key] for key in LOGICAL_FIELDS})
        present = checks.get(check_id, ())
        if not present:
            checks[check_id].append((row, None))
        elif not any(variant["provenance"] == check["provenance"] or result == "CONFLICT"
                     for variant, result in present):
            checks[check_id] = [(row, None)]
    return checks


def _conflicts(snapshots, known):
    executions = defaultdict(list)
    for snapshot in snapshots:
        for row in snapshot["evidence_records"]:
            if row["source_run_id"] is not None or row["source_execution_id"] is not None:
                executions[row["execution_id"]].append(row)
    return set(known) | {eid for eid, rows in executions.items() if execution_outcome(rows) == "CONFLICT"}


def _result(variants):
    if not variants:
        return None
    if any(outcome == "CONFLICT" for _, outcome in variants):
        return "CONFLICT"
    return variants[0][1] if len(variants) == 1 else "AMBIGUOUS"


def _compatible(first, second):
    if any(first[field] is None or second[field] is None for field in ("source_repository", "source_revision")):
        return "unknown_source_identity"
    scope_a, scope_b = _scope(first), _scope(second)
    if scope_a != scope_b:
        return "different_comparison_scope"
    if first["source_kind"] == "github_actions" and first["workflow_name"] is None:
        if first["source_run_id"] != second["source_run_id"]:
            return "unknown_workflow_identity"
    if (first["source_kind"] == "noor_browser" and first["source_revision"] == second["source_revision"]
            and first["snapshot_id"] != second["snapshot_id"]
            and (first["source_execution_id"] is None or second["source_execution_id"] is None)):
        return "unknown_local_execution_identity"
    return None


def _classify(a, b, compatible, same_execution):
    if "CONFLICT" in (a, b):
        return "CONFLICT"
    if not compatible or "AMBIGUOUS" in (a, b):
        return "INCOMPARABLE"
    if b is None:
        return "MISSING"
    if a is None:
        return "NEW"
    if same_execution:
        return "SAME_EXECUTION"
    return TRANSITIONS.get((a, b), "INCOMPLETE")


def compare(baseline, candidate, *, conflicts=(), distinct_executions=False):
    """Compare explicit snapshots, excluding ambiguous or mismatched observations."""
    conflicts = _conflicts((baseline, candidate), conflicts)
    old, new = _index(baseline, conflicts), _index(candidate, conflicts)
    restriction = _compatible(baseline, candidate)
    limits = [ACKNOWLEDGEMENT]
    if restriction:
        limits.append(restriction)
    if baseline["observed_at"] is None or candidate["observed_at"] is None:
        limits.append("Source chronology is unavailable for one or both snapshots.")
    elif time_key(baseline["observed_at"]) >= time_key(candidate["observed_at"]):
        limits.append("Selected order is not established by strictly increasing source observation times.")
    incomplete_collection = any(snap["collection_status"] in ("PARTIAL", "DENIED", "UNAVAILABLE", "INVALID")
                                or snap["diagnostics"] for snap in (baseline, candidate))
    if incomplete_collection:
        limits.append("At least one snapshot has incomplete collection evidence.")
    missing_policy = any(snap["quality_assessment"]["missing_required_checks"] for snap in (baseline, candidate))
    if missing_policy:
        limits.append("At least one recorded policy requires observations missing from its scope.")
    transitions = []
    for cid in sorted(old.keys() | new.keys()):
        a, b = old.get(cid, ()), new.get(cid, ())
        row = (a or b)[0][0]
        before, after = _result(a), _result(b)
        same_execution = (distinct_executions and len(a) == len(b) == 1
                          and a[0][0]["execution_id"] == b[0][0]["execution_id"] is not None)
        transitions.append({"check_id": cid, "check_name": row["source_check_name"], "component": row["component"],
                            "baseline_result": before, "candidate_result": after,
                            "transition": _classify(before, after, restriction is None, same_execution)})
    counts = Counter(row["transition"] for row in transitions)
    comparable = sum(counts[name] for name in TRANSITIONS.values())
    if restriction or (not comparable and counts["INCOMPARABLE"]):
        status = "INCOMPARABLE"
    elif (incomplete_collection or missing_policy or not comparable
          or any(counts[name] for name in ("MISSING", "CONFLICT", "INCOMPARABLE", "INCOMPLETE"))):
        status = "INCOMPLETE"
    else:
        status = "COMPARABLE"
    return {
        "schema_version": 1, "report_kind": "comparison", "baseline": _ref(baseline, conflicts),
        "candidate": _ref(candidate, conflicts),
        "repository": baseline["source_repository"] if baseline["source_repository"] == candidate["source_repository"] else None,
        "comparison_scope": _scope(baseline) if restriction is None else None,
        "comparison_status": status, "comparable_checks": comparable,
        "quality_transitions": transitions, "transition_counts": {name: counts[name] for name in COUNTS},
        "limitations": limits,
    }


def _distributions(snapshots, conflicts, comparisons):
    scopes = defaultdict(lambda: defaultdict(list))
    within_snapshot_conflicts = defaultdict(set)
    descriptors = {}
    for snapshot in snapshots:
        descriptor = _group_scope(snapshot)
        scope_id = digest_payload(descriptor)
        descriptors[scope_id] = descriptor
        within_snapshot_conflicts[scope_id].update(item["execution_id"] for item in snapshot["conflicts"])
        for row in snapshot["evidence_records"]:
            # IDs with no source execution identity cannot count as distinct attempts.
            scopes[scope_id][row["execution_id"]].append(row)
    results = []
    covered_scopes, partial_scopes = set(), set()
    for before, comparison in zip(snapshots, comparisons):
        if comparison["comparison_scope"] is None:
            continue
        scope_id = digest_payload(_group_scope(before))
        counts = comparison["transition_counts"]
        if comparison["comparison_status"] == "COMPARABLE" and not (counts["COVERAGE_LOSS"] or counts["EVIDENCE_LOSS"]):
            covered_scopes.add(scope_id)
        else:
            partial_scopes.add(scope_id)
    for scope_id, jobs in sorted(scopes.items()):
        outcomes = []
        for eid, variants in jobs.items():
            if eid in conflicts or eid in within_snapshot_conflicts[scope_id]:
                outcomes.append("CONFLICT")
            else:
                outcome = execution_outcome(variants)
                outcomes.append("UNKNOWN" if outcome == "CONFLICT" else outcome)
        counts = Counter(outcomes)
        decisive = counts["PASS"] + counts["FAIL"]
        has_rate = decisive and scope_id in covered_scopes - partial_scopes and not counts["CONFLICT"]
        results.append(descriptors[scope_id] | {
            "total": len(jobs), "results": {key: counts[key] for key in (*RESULTS, "CONFLICT")},
            "pass_rate_denominator": decisive, "pass_rate": counts["PASS"] / decisive if has_rate else None,
        })
    return results


def _repeated_failures(snapshots, conflicts):
    observations = defaultdict(dict)
    for snapshot in snapshots:
        scope_id = digest_payload(_group_scope(snapshot))
        for check_id, variants in _index(snapshot, conflicts).items():
            if _result(variants) != "FAIL":
                continue
            row = variants[0][0]
            if row["source_run_id"] is None and row["source_execution_id"] is None:
                continue
            observations[(scope_id, check_id)][row["execution_id"]] = {
                key: row[key] for key in ("execution_id", "source_revision", "source_run_id",
                                          "source_run_attempt", "source_execution_id", "source_check_name")}
    repeated = []
    for (scope_id, cid), executions in sorted(observations.items()):
        if len(executions) > 1:
            refs = [executions[key] for key in sorted(executions)]
            attempts = defaultdict(set)
            for item in refs:
                if item["source_run_id"] is not None:
                    attempts[item["source_run_id"]].add(item["source_run_attempt"])
            repeated.append({"scope_id": scope_id, "check_id": cid, "failures": refs,
                             "across_revisions": len({row["source_revision"] for row in refs}) > 1,
                             "across_attempts": any(len(group) > 1 for group in attempts.values())})
    return repeated


def trends(snapshots, *, conflicts=()):
    """Use caller-selected order, with chronology explicitly qualified."""
    require(bool(snapshots), "empty_trend_selection")
    selected = list({item["snapshot_id"]: item for item in snapshots}.values())
    conflicts = _conflicts(selected, conflicts)
    reports = [compare(before, after, conflicts=conflicts, distinct_executions=True)
               for before, after in zip(selected, selected[1:])]
    counts = Counter()
    for report in reports:
        counts.update(report["transition_counts"])
    times = [time_key(item["observed_at"]) for item in selected]
    chronological = len(times) > 1 and None not in times and all(a < b for a, b in zip(times, times[1:]))
    limits = [
        ACKNOWLEDGEMENT,
        "Distributions are scoped by repository, unit, environment, origin, workflow and policy.",
        "Pass rates require comparable observations without known coverage or evidence loss.",
    ]
    if not chronological:
        limits.append("Chronology is not established. Transitions follow the caller-selected order.")
    if any(report["comparison_scope"] is None for report in reports):
        limits.append("Incompatible adjacent scopes were excluded from comparable counts.")
    return {
        "schema_version": 1, "report_kind": "trend", "snapshots": [_ref(item, conflicts) for item in selected],
        "chronology_established": chronological, "comparisons": reports,
        "observation_counts": _distributions(selected, conflicts, reports),
        "provenance_summary": dict(sorted(Counter(item["provenance"]["origin"] for item in selected).items())),
        "transition_counts": {name: counts[name] for name in COUNTS},
        "comparable_checks": sum(counts[name] for name in TRANSITIONS.values()),
        "repeated_failures": _repeated_failures(selected, conflicts), "limitations": limits,
    }
