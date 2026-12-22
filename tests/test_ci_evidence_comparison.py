import unittest

from devobs.ci_evidence.history.analysis import compare, trends
from devobs.ci_evidence.history.models import make_snapshot
from test_ci_evidence_history_storage import batch


def snapshot(revision, number, outcomes, **options):
    return make_snapshot(batch(revision, number, outcomes=outcomes, **options), workflow_name="CI",
                         imported_at="2026-03-01T00:00:00Z")


class ComparisonTests(unittest.TestCase):
    def test_regression_missing_then_recovery(self):
        a = snapshot("a", 1, (("Build", "success"), ("Test", "success")))
        b = snapshot("b", 2, (("Build", "failure"),))
        c = snapshot("c", 3, (("Build", "success"),))
        first = compare(a, b)
        self.assertEqual(first["transition_counts"]["REGRESSION"], 1)
        self.assertEqual(first["transition_counts"]["MISSING"], 1)
        report = trends([a, a, b, c])
        self.assertEqual(report["transition_counts"]["RECOVERY"], 1)
        self.assertEqual(report["observation_counts"][0]["total"], 4)
