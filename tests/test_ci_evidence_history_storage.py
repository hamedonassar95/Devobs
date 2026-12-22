import tempfile
import unittest
from pathlib import Path

from devobs.ci_evidence.adapters import normalize
from devobs.ci_evidence.history.storage import HistoryStore


def batch(revision="a", run=1, attempt=1, outcomes=(("Build", "success"),), *, repository="owner/project"):
    sha = revision * 40
    return normalize("github_actions", {
        "run": {"id": run, "run_attempt": attempt, "head_sha": sha, "status": "completed",
                "conclusion": "success", "repository": {"full_name": repository}},
        "jobs": {"total_count": len(outcomes), "jobs": [
            {"id": idx, "name": name, "status": "completed", "conclusion": outcome,
             "started_at": "2026-01-01T00:00:00Z", "completed_at": f"2026-01-{run:02}T00:01:00Z"}
            for idx, (name, outcome) in enumerate(outcomes, 1)
        ]},
    }, provenance="synthetic")


class StorageTests(unittest.TestCase):
    def test_create_ingest_close_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.db"
            HistoryStore.initialize(path)
            with HistoryStore(path, write=True) as store:
                first = store.ingest([batch()], workflow_name="CI")
                again = store.ingest([batch()], workflow_name="CI")
                self.assertEqual((first["inserted"], again["duplicates"]), (1, 1))
            with HistoryStore(path) as store:
                self.assertEqual(len(store.list()), 1)
                self.assertEqual(store.load(first["snapshot_ids"])[0]["provenance"]["origin"], "synthetic")
