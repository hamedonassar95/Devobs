"""Explicit local SQLite storage with immutable snapshots and transactional indexes."""

from collections import defaultdict
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import stat

from devobs.integration_control.security import canonical_json, digest_payload

from ..models import MAX_INPUTS, MAX_RECORDS, integer, require
from ..report import execution_outcome
from .models import SCOPE, make_snapshot, time_key

STORAGE_VERSION = 1
APPLICATION_ID = 0x44455648
PAGE_SIZE = 4096
DEFAULT_MAX_BYTES = 64 * 1024 * 1024
MAX_BYTES = 256 * 1024 * 1024
MIN_BYTES = 64 * 1024
MAX_QUERY_RECORDS = 30_000
SCHEMA = """
CREATE TABLE settings (max_pages INTEGER NOT NULL);
CREATE TABLE snapshots (
    snapshot_id TEXT PRIMARY KEY, source_repository TEXT, source_revision TEXT,
    source_run_id INTEGER, source_run_attempt INTEGER, source_kind TEXT NOT NULL,
    execution_environment TEXT NOT NULL, origin TEXT NOT NULL, observed_key TEXT,
    record_count INTEGER NOT NULL, summary TEXT NOT NULL, document TEXT NOT NULL);
CREATE INDEX snapshot_scope ON snapshots (source_repository, source_revision, source_run_id, source_run_attempt);
CREATE INDEX snapshot_order ON snapshots (observed_key DESC, snapshot_id);
CREATE TABLE observations (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id), execution_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL, check_id TEXT NOT NULL, component TEXT NOT NULL,
    result TEXT NOT NULL, source_conclusion TEXT, identified INTEGER NOT NULL,
    PRIMARY KEY (snapshot_id, evidence_id));
CREATE INDEX execution_observations ON observations (execution_id);
"""


class StorageError(RuntimeError):
    def __init__(self, status, diagnostic):
        super().__init__(diagnostic)
        self.status = status


@contextmanager
def _database_errors():
    try:
        yield
    except (OSError, sqlite3.Error) as exc:
        code = getattr(exc, "sqlite_errorcode", 0) & 0xff
        if code == sqlite3.SQLITE_FULL:
            raise StorageError("LIMIT_REACHED", "history_capacity_exceeded") from exc
        raise StorageError("UNAVAILABLE", "history_storage_unavailable") from exc


def _header(snapshot):
    return {key: snapshot[key] for key in ("snapshot_id", *SCOPE, "workflow_name", "source_execution_id",
            "collection_status", "observed_at", "imported_at", "provenance")} | {
                "quality_assessment": snapshot["quality_assessment"]["quality_assessment"],
                "record_count": len(snapshot["evidence_records"]),
                "snapshot_conflict_count": len(snapshot["conflicts"]),
            }


class HistoryStore:
    """Use context managers to close explicit stores. Ordinary opens never create files."""

    @staticmethod
    def initialize(path, max_bytes=DEFAULT_MAX_BYTES):
        require(integer(max_bytes, MIN_BYTES) and max_bytes <= MAX_BYTES, "invalid_storage_limit")
        path = Path(path).absolute()
        with _database_errors():
            path.touch(mode=0o600, exist_ok=False)
            connection = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
            try:
                connection.execute(f"PRAGMA page_size = {PAGE_SIZE}")
                connection.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                connection.execute("INSERT INTO settings VALUES (?)", (max_bytes // PAGE_SIZE,))
                connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                connection.execute(f"PRAGMA user_version = {STORAGE_VERSION}")
                connection.commit()
            finally:
                connection.close()
        return {"schema_version": STORAGE_VERSION, "max_bytes": max_bytes // PAGE_SIZE * PAGE_SIZE}

    def __init__(self, path, *, write=False):
        path = Path(path).absolute()
        self.write = write
        self.connection = None
        with _database_errors():
            if not stat.S_ISREG(path.lstat().st_mode):
                raise StorageError("UNAVAILABLE", "history_requires_regular_file")
            mode = "rw" if write else "ro"
            connection = sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, timeout=2)
            try:
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA trusted_schema = OFF")
                app_id = connection.execute("PRAGMA application_id").fetchone()[0]
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if app_id != APPLICATION_ID or version != STORAGE_VERSION:
                    raise StorageError("UNSUPPORTED_SCHEMA", "unsupported_history_storage_schema")
                pages = connection.execute("SELECT max_pages FROM settings").fetchall()
                page_size = connection.execute("PRAGMA page_size").fetchone()[0]
                if (len(pages) != 1 or page_size != PAGE_SIZE
                        or not integer(pages[0][0], MIN_BYTES // PAGE_SIZE) or pages[0][0] > MAX_BYTES // PAGE_SIZE):
                    raise StorageError("UNAVAILABLE", "invalid_history_storage_limits")
                if connection.execute("PRAGMA page_count").fetchone()[0] > pages[0][0]:
                    raise StorageError("LIMIT_REACHED", "history_capacity_exceeded")
                if write:
                    connection.execute("PRAGMA foreign_keys = ON")
                    connection.execute(f"PRAGMA max_page_count = {pages[0][0]}")
                self.connection = connection
            finally:
                if self.connection is None:
                    connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.connection.close()

    def ingest(self, documents, *, policy=None, workflow_name=None, imported_at=None):
        if not self.write:
            raise StorageError("UNAVAILABLE", "history_store_is_read_only")
        require(isinstance(documents, list) and 0 < len(documents) <= MAX_INPUTS, "invalid_batch_count")
        snapshots, count = [], 0
        for document in documents:
            if type(document) is dict:
                records = document.get("evidence_records", document.get("records"))
                issues = document.get("diagnostics")
                count += sum(len(value) for value in (records, issues) if isinstance(value, list))
                require(count <= MAX_RECORDS, "too_many_records")
            snapshot = make_snapshot(document, policy=policy, workflow_name=workflow_name, imported_at=imported_at)
            snapshots.append(snapshot)
        ids = sorted({snapshot["snapshot_id"] for snapshot in snapshots})
        inserted = 0
        with _database_errors(), self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            for snapshot in snapshots:
                inserted += self._insert(snapshot)
            conflicts = self.conflicts(ids)
            conflicts.update(item["execution_id"] for snapshot in snapshots for item in snapshot["conflicts"])
        return {"status": "CONFLICT" if conflicts else "INSERTED" if inserted else "ALREADY_PRESENT",
                "snapshot_ids": ids, "inserted": inserted, "duplicates": len(snapshots) - inserted,
                "conflicting_execution_count": len(conflicts)}

    def _insert(self, snapshot):
        sid = snapshot["snapshot_id"]
        rows = snapshot["evidence_records"]
        fields = tuple(snapshot[key] for key in SCOPE)
        cursor = self.connection.execute(
            "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(snapshot_id) DO NOTHING",
            (sid, *fields, snapshot["provenance"]["origin"], time_key(snapshot["observed_at"]), len(rows),
             canonical_json(_header(snapshot)), canonical_json(snapshot)),
        )
        if cursor.rowcount:
            self.connection.executemany("INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
                (sid, row["execution_id"], row["evidence_id"], row["check_id"], row["component"], row["result"],
                 row["source_conclusion"], int(row["source_run_id"] is not None or row["source_execution_id"] is not None))
                for row in rows
            ])
        return cursor.rowcount

    def conflicts(self, snapshot_ids):
        conflicts = set()
        with _database_errors():
            for sid in set(snapshot_ids):
                records = self.connection.execute(
                    "SELECT DISTINCT execution_id, check_id, result, source_conclusion FROM observations "
                    "WHERE identified = 1 AND execution_id IN (SELECT execution_id FROM observations "
                    "WHERE snapshot_id = ? AND identified = 1)", (sid,),
                )
                groups = defaultdict(list)
                for row in records:
                    groups[row["execution_id"]].append(row)
                conflicts.update(eid for eid, rows in groups.items() if execution_outcome(rows) == "CONFLICT")
        return conflicts

    def load(self, ids):
        from .query import load_snapshots

        return load_snapshots(self, ids)

    def list(self, filters=None, *, limit=50):
        from .query import list_snapshots

        return list_snapshots(self, filters, limit=limit)


def decode_snapshot(document, expected):
    try:
        value = json.loads(document)
        payload = {key: item for key, item in value.items() if key not in ("snapshot_id", "imported_at")}
        if value.get("snapshot_id") == expected == digest_payload(payload):
            return value
    except (ValueError, AttributeError, RecursionError):
        pass
    raise StorageError("UNAVAILABLE", "invalid_stored_snapshot")
