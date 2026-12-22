"""Bounded, deterministic history reads and validated filter selectors."""

import json
import re

from devobs.integration_control.security import SHA_RE

from ..models import BROWSERS, KINDS, MAX_INPUTS, NOOR_COMPONENTS, RESULTS, integer, matches, repository, require, timestamp
from .models import ORIGINS, time_key
from .storage import MAX_QUERY_RECORDS, _database_errors, decode_snapshot

SNAPSHOT_ID = re.compile(r"[0-9a-f]{64}", re.ASCII)
MAX_RESULTS = 100
SCOPE_FILTERS = {
    "repository": ("source_repository", lambda value: value == repository(value)),
    "revision": ("source_revision", lambda value: matches(value, SHA_RE)),
    "run": ("source_run_id", lambda value: integer(value, 1)),
    "attempt": ("source_run_attempt", lambda value: integer(value, 1)),
    "kind": ("source_kind", lambda value: value in KINDS),
    "environment": ("execution_environment",
                    lambda value: value in ("hosted:github_actions", *(f"local:{b}" for b in BROWSERS))),
    "origin": ("origin", lambda value: value in ORIGINS),
}
ROW_FILTERS = {"component": ("workflow_job", *NOOR_COMPONENTS), "result": RESULTS}


def list_snapshots(store, filters=None, *, limit=50):
    require(integer(limit, 1) and limit <= MAX_RESULTS, "invalid_query_limit")
    filters = {} if filters is None else filters
    require(type(filters) is dict and filters.keys() <= SCOPE_FILTERS.keys() | ROW_FILTERS.keys() | {"after", "before"},
            "invalid_history_filter")
    clauses, parameters, row_clauses, row_parameters = [], [], [], []
    for key, (column, valid) in SCOPE_FILTERS.items():
        if key in filters:
            require(valid(filters[key]), "invalid_" + key)
            clauses.append(f"s.{column} = ?")
            parameters.append(filters[key])
    for column, choices in ROW_FILTERS.items():
        if column in filters:
            require(filters[column] in choices, "invalid_" + column)
            row_clauses.append(f"o.{column} = ?")
            row_parameters.append(filters[column])
    start = timestamp(filters["after"]) if "after" in filters else None
    end = timestamp(filters["before"]) if "before" in filters else None
    require(("after" not in filters or start is not None) and ("before" not in filters or end is not None),
            "invalid_observation_range")
    require(start is None or end is None or time_key(start) <= time_key(end), "invalid_observation_range")
    if start is not None:
        clauses.append("s.observed_key >= ?")
        parameters.append(time_key(start))
    if end is not None:
        clauses.append("s.observed_key <= ?")
        parameters.append(time_key(end))
    if row_clauses:
        clauses.append("EXISTS (SELECT 1 FROM observations o WHERE o.snapshot_id = s.snapshot_id AND "
                       + " AND ".join(row_clauses) + ")")
        parameters.extend(row_parameters)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with _database_errors():
        rows = store.connection.execute(
            "SELECT s.snapshot_id, s.summary FROM snapshots s" + where
            + " ORDER BY s.observed_key DESC, s.snapshot_id LIMIT ?", (*parameters, limit),
        ).fetchall()
        ids = [row["snapshot_id"] for row in rows]
        conflicts = store.conflicts(ids)
        by_snapshot = set()
        if conflicts:
            slots = ",".join("?" for _ in ids)
            relations = store.connection.execute(
                "SELECT DISTINCT snapshot_id, execution_id FROM observations "
                f"WHERE identified = 1 AND snapshot_id IN ({slots})", ids,
            )
            by_snapshot = {row["snapshot_id"] for row in relations if row["execution_id"] in conflicts}
    return [dict(json.loads(row["summary"]), historical_conflict=row["snapshot_id"] in by_snapshot) for row in rows]


def load_snapshots(store, ids):
    require(isinstance(ids, (list, tuple)) and 0 < len(ids) <= MAX_INPUTS and
            all(matches(sid, SNAPSHOT_ID) for sid in ids), "invalid_snapshot_selection")
    snapshots = {}
    records = 0
    with _database_errors(), store.connection:
        store.connection.execute("BEGIN")
        for sid in dict.fromkeys(ids):
            metadata = store.connection.execute("SELECT record_count FROM snapshots WHERE snapshot_id = ?", (sid,)).fetchone()
            require(metadata is not None, "snapshot_not_found")
            records += metadata["record_count"]
            require(records <= MAX_QUERY_RECORDS, "report_record_limit")
            document = store.connection.execute("SELECT document FROM snapshots WHERE snapshot_id = ?", (sid,)).fetchone()
            snapshots[sid] = decode_snapshot(document["document"], sid)
    return [snapshots[sid] for sid in ids]
