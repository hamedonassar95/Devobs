"""Bounded, deterministic history reads and validated filter selectors."""

import json
import re

from devobs.integration_control.security import SHA_RE

from ..models import BROWSERS, KINDS, MAX_INPUTS, NOOR_COMPONENTS, RESULTS, integer, matches, repository, require, timestamp
from .models import ORIGINS, time_key
from .storage import MAX_QUERY_RECORDS, StorageError, _database_errors, decode_snapshot

SNAPSHOT_ID = re.compile(r"[0-9a-f]{64}", re.ASCII)
MAX_RESULTS = 100
SCOPE_FILTERS = {
    "repository": lambda value: value == repository(value),
    "revision": lambda value: matches(value, SHA_RE),
    "run": lambda value: integer(value, 1),
    "attempt": lambda value: integer(value, 1),
    "kind": lambda value: value in KINDS,
    "environment": lambda value: value in ("hosted:github_actions", *(f"local:{b}" for b in BROWSERS)),
    "origin": lambda value: value in ORIGINS,
}
ROW_FILTERS = {"component": ("workflow_job", *NOOR_COMPONENTS), "result": RESULTS}
QUERY = """
SELECT s.snapshot_id, s.summary FROM snapshots s
WHERE (:repository IS NULL OR s.source_repository = :repository)
  AND (:revision IS NULL OR s.source_revision = :revision)
  AND (:run IS NULL OR s.source_run_id = :run)
  AND (:attempt IS NULL OR s.source_run_attempt = :attempt)
  AND (:kind IS NULL OR s.source_kind = :kind)
  AND (:environment IS NULL OR s.execution_environment = :environment)
  AND (:origin IS NULL OR s.origin = :origin)
  AND (:after IS NULL OR s.observed_key >= :after)
  AND (:before IS NULL OR s.observed_key <= :before)
  AND ((:component IS NULL AND :result IS NULL) OR EXISTS (
      SELECT 1 FROM observations o WHERE o.snapshot_id = s.snapshot_id
        AND (:component IS NULL OR o.component = :component)
        AND (:result IS NULL OR o.result = :result)
  ))
ORDER BY s.observed_key DESC, s.snapshot_id LIMIT :limit
"""


def list_snapshots(store, filters=None, *, limit=50):
    require(integer(limit, 1) and limit <= MAX_RESULTS, "invalid_query_limit")
    filters = {} if filters is None else filters
    require(type(filters) is dict and filters.keys() <= SCOPE_FILTERS.keys() | ROW_FILTERS.keys() | {"after", "before"},
            "invalid_history_filter")
    for key, valid in SCOPE_FILTERS.items():
        if key in filters:
            require(valid(filters[key]), "invalid_" + key)
    for column, choices in ROW_FILTERS.items():
        if column in filters:
            require(filters[column] in choices, "invalid_" + column)
    start = timestamp(filters["after"]) if "after" in filters else None
    end = timestamp(filters["before"]) if "before" in filters else None
    require(("after" not in filters or start is not None) and ("before" not in filters or end is not None),
            "invalid_observation_range")
    require(start is None or end is None or time_key(start) <= time_key(end), "invalid_observation_range")
    parameters = {key: filters.get(key) for key in (*SCOPE_FILTERS, *ROW_FILTERS)}
    with _database_errors(), store.connection:
        store.connection.execute("BEGIN")
        rows = store.connection.execute(QUERY, {**parameters, "after": time_key(start),
                                        "before": time_key(end), "limit": limit}).fetchall()
        ids = [row["snapshot_id"] for row in rows]
        conflicts = store.conflicts(ids)
        by_snapshot = set()
        if conflicts:
            for sid in ids:
                relations = store.connection.execute(
                    "SELECT DISTINCT execution_id FROM observations WHERE identified = 1 AND snapshot_id = ?", (sid,),
                )
                if any(row["execution_id"] in conflicts for row in relations):
                    by_snapshot.add(sid)
    try:
        result = []
        for row in rows:
            summary = json.loads(row["summary"])
            if summary.get("snapshot_id") != row["snapshot_id"]:
                raise ValueError("summary identity mismatch")
            result.append(dict(summary, historical_conflict=row["snapshot_id"] in by_snapshot))
        return result
    except (ValueError, AttributeError, RecursionError) as exc:
        raise StorageError("UNAVAILABLE", "invalid_stored_summary") from exc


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
