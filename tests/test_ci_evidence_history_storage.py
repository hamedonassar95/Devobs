import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from devobs.ci_evidence.adapters import normalize
from devobs.ci_evidence.history.storage import MIN_BYTES, HistoryStore, StorageError
from devobs.ci_evidence.models import EvidenceError


def batch(revision="a", run=1, attempt=1, outcomes=(("Build", "success"),), *,
          repository="owner/project", provenance="synthetic"):
    sha = revision * 40
    return normalize("github_actions", {
        "run": {"id": run, "run_attempt": attempt, "head_sha": sha, "status": "completed",
                "conclusion": "success", "repository": {"full_name": repository}},
        "jobs": {"total_count": len(outcomes), "jobs": [
            {"id": idx, "name": name, "status": "completed", "conclusion": outcome,
             "started_at": "2026-01-01T00:00:00Z", "completed_at": f"2026-01-{run:02}T00:01:00Z"}
            for idx, (name, outcome) in enumerate(outcomes, 1)
        ]},
    }, provenance=provenance)


class StorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "history.db"

    def test_create_ingest_close_and_reopen(self):
        HistoryStore.initialize(self.path)
        with HistoryStore(self.path, write=True) as store:
            self.assertEqual(store.list(), [])
            first = store.ingest([batch()], workflow_name="CI", imported_at="2026-02-01T00:00:00Z")
            reordered = json.loads(json.dumps(batch(), sort_keys=True))
            again = store.ingest([reordered], workflow_name="CI", imported_at="2026-03-01T00:00:00Z")
            self.assertEqual((first["inserted"], again["duplicates"]), (1, 1))
            self.assertEqual(first["snapshot_ids"], again["snapshot_ids"])
        restore = self.path.with_name("restored.db")
        with self.path.open("rb") as source, restore.open("xb") as destination:
            shutil.copyfileobj(source, destination)
        with HistoryStore(restore) as store:
            self.assertEqual(len(store.list()), 1)
            snapshot = store.load(first["snapshot_ids"])[0]
            self.assertEqual(snapshot["provenance"]["origin"], "synthetic")
            self.assertEqual(snapshot["imported_at"], "2026-02-01T00:00:00Z")
            self.assertEqual(snapshot["observed_at"], "2026-01-01T00:01:00Z")

    def test_existing_missing_read_only_and_newer_version(self):
        with self.assertRaisesRegex(StorageError, "unavailable"):
            HistoryStore(self.path)
        self.assertFalse(self.path.exists())
        HistoryStore.initialize(self.path)
        with self.assertRaises(StorageError):
            HistoryStore.initialize(self.path)
        with HistoryStore(self.path) as store:
            with self.assertRaisesRegex(StorageError, "read_only"):
                store.ingest([batch()])
        connection = sqlite3.connect(self.path)
        try:
            connection.execute("PRAGMA user_version = 2")
        finally:
            connection.close()
        with self.assertRaises(StorageError) as caught:
            HistoryStore(self.path)
        self.assertEqual(caught.exception.status, "UNSUPPORTED_SCHEMA")

    def test_full_validation_and_transaction_rollback(self):
        HistoryStore.initialize(self.path)
        with HistoryStore(self.path, write=True) as store:
            with self.assertRaises(EvidenceError):
                store.ingest([batch(), {"invalid": True}])
            self.assertEqual(store.list(), [])
            store.connection.execute(
                "CREATE TRIGGER fixture_fault BEFORE INSERT ON observations WHEN NEW.result = 'FAIL' "
                "BEGIN SELECT RAISE(ABORT, 'simulated insert failure'); END"
            )
            with self.assertRaises(StorageError):
                store.ingest([batch(), batch("b", 2, outcomes=(("Build", "failure"),))])
            self.assertEqual(store.list(), [])
            self.assertEqual(store.connection.execute("SELECT count(*) FROM observations").fetchone()[0], 0)
            self.assertEqual(store.ingest([batch()])["inserted"], 1)

    def test_storage_capacity_rejects_batch_without_data_loss(self):
        HistoryStore.initialize(self.path, MIN_BYTES)
        with HistoryStore(self.path, write=True) as store:
            first = store.ingest([batch()])
            big = batch("b", 2, outcomes=tuple((f"Job {n}", "success") for n in range(100)))
            with self.assertRaises(StorageError) as caught:
                store.ingest([big])
            self.assertEqual(caught.exception.status, "LIMIT_REACHED")
            self.assertEqual([row["snapshot_id"] for row in store.list()], first["snapshot_ids"])

    def test_unrelated_scopes_filters_and_conflict_retention(self):
        HistoryStore.initialize(self.path)
        with HistoryStore(self.path, write=True) as store:
            first = store.ingest([batch()])
            variant = store.ingest([batch(outcomes=(("Build", "failure"),))])
            self.assertEqual(variant["status"], "CONFLICT")
            self.assertEqual(variant["conflicting_execution_count"], 1)
            retry = store.ingest([batch(attempt=2)])
            separate = store.ingest([batch(repository="owner/other")])
            self.assertEqual(retry["status"], "INSERTED")
            self.assertEqual(separate["status"], "INSERTED")
            self.assertEqual(len(store.list({"repository": "owner/project", "run": 1, "attempt": 1})), 2)
            found = store.list({"component": "workflow_job", "result": "FAIL", "origin": "synthetic",
                                "environment": "hosted:github_actions", "revision": "a" * 40,
                                "after": "2026-01-01T00:01:00Z", "before": "2026-01-01T00:01:00Z"}, limit=1)
            self.assertEqual([row["snapshot_id"] for row in found], variant["snapshot_ids"])
            self.assertTrue(found[0]["historical_conflict"])
            self.assertEqual(len(store.conflicts(first["snapshot_ids"])), 1)
            self.assertFalse(store.conflicts(retry["snapshot_ids"]))
            with self.assertRaises(EvidenceError):
                store.list({"after": "invalid"})
            with self.assertRaises(EvidenceError):
                store.list(limit=101)

    def test_browser_conflict_without_execution_id_is_preserved_in_snapshot(self):
        document = normalize("noor_browser", {"records": [
            {"schema_version": 1, "source_revision": "a" * 40, "test_identifier": "Demo.startup",
             "component": "startup", "result": result, "failure_category": failure,
             "evidence_summary": summary, "browser_engine": "chromium", "duration_ms": 1}
            for result, failure, summary in (("PASS", None, "expected_behavior_observed"),
                                              ("FAIL", "ASSERTION_FAILURE", "expectation_failed"))
        ]}, provenance="synthetic")
        HistoryStore.initialize(self.path)
        with HistoryStore(self.path, write=True) as store:
            inserted = store.ingest([document])
            self.assertEqual(inserted["status"], "CONFLICT")
            self.assertEqual(store.list()[0]["snapshot_conflict_count"], 1)
            self.assertFalse(store.list()[0]["historical_conflict"])
            self.assertEqual(len(store.load(inserted["snapshot_ids"])[0]["conflicts"]), 1)

    def test_corrupt_summary_returns_structured_storage_error(self):
        HistoryStore.initialize(self.path)
        with HistoryStore(self.path, write=True) as store:
            store.ingest([batch()])
            with store.connection:
                store.connection.execute("UPDATE snapshots SET summary = 'invalid fixture JSON'")
        with HistoryStore(self.path) as store:
            with self.assertRaisesRegex(StorageError, "invalid_stored_summary"):
                store.list()
