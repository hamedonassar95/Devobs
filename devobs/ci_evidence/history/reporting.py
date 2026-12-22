"""Render deterministic Markdown with the existing literal formatting rules."""

from ..report import _literal


def _section(lines, title, items):
    items = list(items)
    lines.extend(("", f"## {title}", "", *(f"- {item}" for item in items or ["None"])))


def _reference(ref):
    return (f"{_literal(ref['source_repository'])} revision {_literal(ref['source_revision'])}, "
            f"run {_literal(ref['source_run_id'])} attempt {_literal(ref['source_run_attempt'])}, "
            f"snapshot {_literal(ref['snapshot_id'])}, origin {_literal(ref['provenance']['origin'])}, "
            f"authentication {_literal(ref['provenance']['authentication'])}, "
            f"collected {_literal(ref['collection_status'])}, assessment {_literal(ref['recorded_assessment'])}")


def render_markdown(report):
    lines = ["# CI evidence history", "", f"Comparable transitions **{report['comparable_checks']}**"]
    comparison = report["report_kind"] == "comparison"
    pairs = [report] if comparison else report["comparisons"]
    refs = [report["baseline"], report["candidate"]] if comparison else report["snapshots"]
    _section(lines, "Baseline and candidate" if comparison else "Selected snapshots", map(_reference, refs))
    _section(lines, "Transition counts", (f"{_literal(key)} {value}" for key, value in report["transition_counts"].items()))
    for index, pair in enumerate(pairs, 1):
        scope = pair["comparison_scope"]
        scope_items = [f"{key} {_literal(value)}" for key, value in scope.items()] if scope else []
        _section(lines, f"Comparison {index} scope", [f"Status {_literal(pair['comparison_status'])}", *scope_items])
        _section(lines, f"Comparison {index} observations", (
            f"{_literal(row['check_name'])} ({_literal(row['component'])}) "
            f"{_literal(row['baseline_result'])} → {_literal(row['candidate_result'])} "
            f"**{row['transition']}**" for row in pair["quality_transitions"]))
        if not comparison:
            _section(lines, f"Comparison {index} limitations", pair["limitations"])
    if not comparison:
        _section(lines, "Observation counts", (
            f"{_literal(row['source_repository'])} {_literal(row['source_kind'])} "
            f"{_literal(row['execution_environment'])} origin {_literal(row['origin'])}, "
            f"total {row['total']}, pass-rate denominator {row['pass_rate_denominator']}, "
            f"pass rate {format(row['pass_rate'], '.1%') if row['pass_rate'] is not None else 'unavailable'}, "
            f"distribution {', '.join(f'{key} {value}' for key, value in row['results'].items())}"
            for row in report["observation_counts"]))
        _section(lines, "Repeated failures", (
            f"{_literal(item['failures'][0]['source_check_name'])}, {len(item['failures'])} distinct executions, "
            f"across revisions {_literal(item['across_revisions'])}, across attempts {_literal(item['across_attempts'])}"
            for item in report["repeated_failures"]))
    _section(lines, "Limitations", report["limitations"])
    return "\n".join(lines) + "\n"
