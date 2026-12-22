import unittest

from devobs.ci_evidence.history.analysis import compare, trends
from devobs.ci_evidence.history.models import make_snapshot
from devobs.ci_evidence.models import POLICY_FIELDS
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
        self.assertEqual(first["comparison_status"], "INCOMPLETE")
        report = trends([a, a, b, c])
        self.assertEqual(report["transition_counts"]["RECOVERY"], 1)
        self.assertEqual(report["observation_counts"][0]["total"], 4)

    def test_result_transitions_and_rate_denominator(self):
        a = snapshot("a", 1, (("Build", "success"), ("Run", "success"), ("Bad", "failure"), ("Stable", "success")))
        b = snapshot("b", 2, (("Build", "skipped"), ("Run", "action_required"), ("Bad", "failure"),
                              ("Stable", "success"), ("New", "success")))
        result = compare(a, b)
        for transition in ("COVERAGE_LOSS", "EVIDENCE_LOSS", "PERSISTENT_FAILURE", "STABLE_PASS", "NEW"):
            self.assertEqual(result["transition_counts"][transition], 1)
        self.assertEqual(result["comparable_checks"], 4)
        counts = trends([a, b])["observation_counts"][0]
        self.assertEqual((counts["total"], counts["pass_rate_denominator"], counts["pass_rate"]), (9, 7, None))
        c = snapshot("c", 3, (("Build", "success"),))
        d = snapshot("d", 4, (("Build", "failure"),))
        decisive = trends([c, d])["observation_counts"][0]
        self.assertEqual((decisive["pass_rate_denominator"], decisive["pass_rate"]), (2, 0.5))
        empty = snapshot("c", 3, (("Build", "skipped"),))
        self.assertIsNone(trends([empty])["observation_counts"][0]["pass_rate"])
        self.assertEqual(compare(a, a)["transition_counts"]["STABLE_PASS"], 3)

    def test_conflicts_and_ambiguous_jobs_are_not_comparable(self):
        a = snapshot("a", 1, (("Build", "success"),))
        contradictory = snapshot("a", 1, (("Build", "failure"),))
        self.assertEqual(compare(a, contradictory)["transition_counts"]["CONFLICT"], 1)
        self.assertEqual(trends([a, contradictory])["observation_counts"][0]["results"]["CONFLICT"], 1)
        b = snapshot("b", 2, (("Build", "success"), ("Build", "failure")))
        self.assertEqual(compare(a, b)["transition_counts"]["INCOMPARABLE"], 1)

    def test_repository_origin_and_workflow_are_isolated(self):
        a = snapshot("a", 1, (("Build", "success"),))
        variants = [
            snapshot("b", 2, (("Build", "failure"),), repository="owner/other"),
            snapshot("b", 2, (("Build", "failure"),), provenance="user_supplied"),
            make_snapshot(batch("b", 2), workflow_name="release"),
            make_snapshot(batch("b", 2)),
        ]
        for candidate in variants:
            with self.subTest(candidate=candidate["snapshot_id"]):
                result = compare(a, candidate)
                self.assertIsNone(result["comparison_scope"])
                self.assertEqual(result["comparison_status"], "INCOMPARABLE")
                self.assertEqual(result["comparable_checks"], 0)
                self.assertGreater(result["transition_counts"]["INCOMPARABLE"], 0)

    def test_zero_comparable_checks_has_no_pass_rate(self):
        a = snapshot("a", 1, (("Build", "success"),))
        b = snapshot("b", 2, (("Build", "success"),), repository="owner/other")
        report = trends([a, b])
        self.assertEqual(report["comparable_checks"], 0)
        self.assertTrue(all(row["pass_rate"] is None for row in report["observation_counts"]))
        self.assertIsNone(trends([a])["observation_counts"][0]["pass_rate"])

    def test_required_policy_scope_and_missing_check(self):
        baseline = batch("a", 1, outcomes=(("Build", "success"), ("Tests", "success")))
        candidate = batch("b", 2)
        old_checks = [{key: row[key] for key in POLICY_FIELDS} for row in baseline["records"]]
        new_checks = [dict(row, source_revision="b" * 40, source_run_id=2) for row in old_checks]
        old = make_snapshot(baseline, workflow_name="CI", policy={"schema_version": 1, "required_checks": old_checks})
        new = make_snapshot(candidate, workflow_name="CI", policy={"schema_version": 1, "required_checks": new_checks})
        self.assertEqual(new["quality_assessment"]["quality_assessment"], "INCOMPLETE")
        self.assertEqual(compare(old, new)["transition_counts"]["MISSING"], 1)
        self.assertIsNone(compare(old, snapshot("b", 2, (("Build", "success"),)))["comparison_scope"])

    def test_repeated_failure_attempts_and_revisions_are_not_flakiness(self):
        attempts = [
            make_snapshot(batch("a", 1, attempt, (("Build", "failure"),)), workflow_name="CI")
            for attempt in (1, 2)
        ]
        different = snapshot("b", 2, (("Build", "failure"),))
        report = trends([attempts[0], attempts[0], attempts[1], different])
        repeated = report["repeated_failures"][0]
        self.assertTrue(repeated["across_attempts"])
        self.assertTrue(repeated["across_revisions"])
        self.assertEqual(len(repeated["failures"]), 3)
        self.assertFalse(report["chronology_established"])
        self.assertEqual(report["observation_counts"][0]["total"], 3)

    def test_missing_timestamps_and_mixed_browser_engines(self):
        from devobs.ci_evidence.adapters import normalize
        observations = {"schema_version": 1, "source_revision": "a" * 40, "test_identifier": "video.startup",
                        "component": "startup", "result": "PASS", "failure_category": None,
                        "evidence_summary": "expected_behavior_observed", "duration_ms": 1}
        a, b = [
            make_snapshot(normalize("noor_browser", {"records": [dict(observations, browser_engine=engine)]},
                                    provenance="synthetic"))
            for engine in ("chromium", "webkit")
        ]
        self.assertEqual(compare(a, b)["comparable_checks"], 0)
        report = trends([a, b])
        self.assertFalse(report["chronology_established"])
        self.assertEqual(len(report["observation_counts"]), 2)
