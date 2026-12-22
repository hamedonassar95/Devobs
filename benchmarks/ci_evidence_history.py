"""Measure an isolated, synthetic CI history workload without network access."""

import argparse
import json
from pathlib import Path
import platform
import sqlite3
import tempfile
from time import perf_counter

from devobs.ci_evidence.adapters import normalize
from devobs.ci_evidence.history.analysis import compare, trends
from devobs.ci_evidence.history.reporting import render_markdown
from devobs.ci_evidence.history.storage import HistoryStore
from devobs.integration_control.security import canonical_json


def fixture(run, jobs):
    return normalize("github_actions", {
        "run": {"id": run, "run_attempt": 1, "head_sha": str(run) * 40,
                "repository": {"full_name": "example/benchmark"}, "status": "completed",
                "conclusion": "success" if run == 1 else "failure"},
        "jobs": {"total_count": jobs, "jobs": [
            {"id": n, "name": f"Check {n}", "status": "completed",
             "conclusion": "failure" if run == 2 and n % 31 == 0 else "success",
             "started_at": f"2026-01-0{run}T00:00:00Z", "completed_at": f"2026-01-0{run}T00:01:00Z"}
            for n in range(1, jobs + 1)
        ]},
    }, provenance="synthetic")


def measure(action):
    started = perf_counter()
    value = action()
    return value, round(1000 * (perf_counter() - started), 2)


def peak_rss():
    if platform.system() == "Linux":
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return None


def benchmark(count):
    docs = [fixture(1, count // 2), fixture(2, count // 2)]
    with tempfile.TemporaryDirectory(prefix="devobs-bench-") as tmp:
        db = Path(tmp) / "history.sqlite"
        HistoryStore.initialize(db)
        with HistoryStore(db, write=True) as store:
            inserted, ingest_ms = measure(lambda: store.ingest(docs, workflow_name="CI"))
        with HistoryStore(db) as store:
            ordered, query_ms = measure(lambda: store.load([item["snapshot_id"] for item in reversed(store.list())]))
        comparison, compare_ms = measure(lambda: compare(*ordered))
        report, trend_ms = measure(lambda: trends(ordered))
        _, render_ms = measure(lambda: (canonical_json(report), render_markdown(report)))
        if inserted["inserted"] != 2 or comparison["comparable_checks"] != count // 2:
            raise RuntimeError("The synthetic scenario did not produce its expected comparable scope")
        return {
            "records": count, "ingestion_ms": ingest_ms, "query_ms": query_ms, "comparison_ms": compare_ms,
            "trend_ms": trend_ms, "render_json_markdown_ms": render_ms, "database_bytes": db.stat().st_size,
            "peak_process_rss_kib": peak_rss(),
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "system": platform.system(), "machine": platform.machine(),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("count", type=int, choices=(100, 1000, 10000))
    args = parser.parse_args()
    print(json.dumps(benchmark(args.count), sort_keys=True))
