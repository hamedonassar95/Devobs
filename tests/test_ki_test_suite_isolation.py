"""Regression tests for routine versus controlled KI test execution."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import run_ki_test_suite as suite_runner


ROOT = Path(__file__).resolve().parents[1]


class SuiteClassificationTests(unittest.TestCase):
    def test_known_heldout_test_ids_are_controlled(self):
        ids = [
            "tests.test_rag_evaluation_engine.RAGEvaluationEngineTests.test_approved_dataset_and_counts_are_reported",
            "tests.test_synthetic_evaluation.SyntheticEvaluationDatasetTests.test_valid_dataset_has_required_minimum_and_deterministic_summary",
            "tests.test_rag_metric_contract.VersionedContractTests.test_review_report_does_not_activate_proposed_criteria",
            "tests.test_rag_metric_contract.VersionedContractTests.test_cli_emits_pending_contract_without_rewriting_history",
            "tests.test_rag_evaluation_engine.RAGEvaluationMetricsTests.test_hand_calculated_binary_relevance_metrics",
            "tests.test_rag_metric_contract.PrecisionFeasibilityTests.test_hand_calculated_fixed_k_bounds_and_normalization",
        ]
        actual = suite_runner.classify_test_ids(ids, suite_runner.inventory_digest(ids))
        self.assertEqual([actual[item] for item in ids], ["controlled", "controlled", "controlled", "controlled", "standard", "standard"])

        def forbidden_heldout_case(case):
            case.fail("a standard selection must never execute this controlled case")

        def standard_metric_case(case):
            case.assertTrue(True)

        HeldoutCase = type("RAGEvaluationEngineTests", (unittest.TestCase,), {
            "__module__": "tests.test_rag_evaluation_engine",
            "test_approved_dataset_and_counts_are_reported": forbidden_heldout_case,
        })
        MetricCase = type("RAGEvaluationMetricsTests", (unittest.TestCase,), {
            "__module__": "tests.test_rag_evaluation_engine",
            "test_hand_calculated_binary_relevance_metrics": standard_metric_case,
        })
        heldout_case = HeldoutCase("test_approved_dataset_and_counts_are_reported")
        metric_case = MetricCase("test_hand_calculated_binary_relevance_metrics")
        selected, counts = suite_runner.select_test_cases(
            [heldout_case, metric_case],
            {heldout_case.id(): "controlled", metric_case.id(): "standard"},
            "standard",
            authorized=False,
        )
        self.assertEqual([case.id() for case in selected], [metric_case.id()])
        self.assertEqual(counts, {"standard": 1, "controlled": 1})

    def test_unknown_test_path_fails_closed(self):
        ids = ["other.tests.TestCase.test_unclassified"]
        with self.assertRaisesRegex(suite_runner.SuiteIsolationError, "test_inventory_mismatch"):
            suite_runner.classify_test_ids(ids, suite_runner.EXPECTED_TEST_INVENTORY_SHA256)

    def test_unknown_class_in_sensitive_module_fails_closed(self):
        ids = ["tests.test_rag_evaluation_engine.UnclassifiedTests.test_unknown"]
        with self.assertRaisesRegex(suite_runner.SuiteIsolationError, "test_classification_unknown"):
            suite_runner.classify_test_ids(ids, suite_runner.inventory_digest(ids))

    def test_inventory_digest_detects_added_or_removed_tests(self):
        approved = ["tests.test_example.ExampleTests.test_one"]
        changed = approved + ["tests.test_example.ExampleTests.test_two"]
        with self.assertRaisesRegex(suite_runner.SuiteIsolationError, "test_inventory_mismatch"):
            suite_runner.classify_test_ids(changed, suite_runner.inventory_digest(approved))

    def test_duplicate_test_ids_are_rejected(self):
        ids = ["tests.test_example.ExampleTests.test_one"] * 2
        with self.assertRaisesRegex(suite_runner.SuiteIsolationError, "test_inventory_duplicate"):
            suite_runner.classify_test_ids(ids, suite_runner.inventory_digest(ids))

    def test_invalid_suite_name_is_rejected(self):
        with self.assertRaisesRegex(suite_runner.SuiteIsolationError, "suite_name_invalid"):
            suite_runner.select_test_cases([], {}, "unknown", authorized=False)

    def test_import_time_frozen_data_reads_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            test_root = Path(directory) / "tests"
            test_root.mkdir()
            (test_root / "test_ki_test_suite_isolation.py").write_text(
                "from pathlib import Path\n"
                "FROZEN = Path('knowledge/evaluation/synthetic_corpus.jsonl').read_text()\n"
                "class SuiteClassificationTests:\n"
                "    def test_example(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(suite_runner.SuiteIsolationError, "test_import_time_io_or_evaluation"):
                suite_runner.verify_test_import_safety(test_root)

    def test_function_body_data_read_does_not_run_during_module_import(self):
        with tempfile.TemporaryDirectory() as directory:
            test_root = Path(directory) / "tests"
            test_root.mkdir()
            (test_root / "test_ki_test_suite_isolation.py").write_text(
                "from pathlib import Path\n"
                "class SuiteClassificationTests:\n"
                "    def test_example(self):\n"
                "        return Path('knowledge/evaluation/synthetic_corpus.jsonl').read_text()\n",
                encoding="utf-8",
            )
            self.assertEqual(suite_runner.verify_test_import_safety(test_root), 1)

    def test_test_loader_adds_repository_root_for_scripts_imports(self):
        with tempfile.TemporaryDirectory() as directory:
            repository_root = Path(directory)
            test_root = repository_root / "tests"
            support_root = repository_root / "workspace_support"
            test_root.mkdir()
            support_root.mkdir()
            (support_root / "__init__.py").write_text("", encoding="utf-8")
            (support_root / "fixture_helper.py").write_text("VALUE = 7\n", encoding="utf-8")
            (test_root / "test_bootstrap.py").write_text(
                "import unittest\n"
                "from workspace_support.fixture_helper import VALUE\n"
                "class ImportPathCase(unittest.TestCase):\n"
                "    def test_repository_root_import(self):\n"
                "        self.assertEqual(VALUE, 7)\n",
                encoding="utf-8",
            )
            module = "tests.test_bootstrap"
            expected = {module: {module + ".ImportPathCase.test_repository_root_import"}}
            blocked_paths = {str(repository_root), str(test_root), ""}
            clean_path = [entry for entry in suite_runner.sys.path if entry not in blocked_paths]
            with mock.patch.object(suite_runner.sys, "path", clean_path):
                cases = suite_runner.load_test_cases_for_modules(test_root, [module], expected)
            self.assertEqual(len(cases), 1)


class ApprovalBoundaryTests(unittest.TestCase):
    def test_controlled_execution_requires_dispatch_main_and_verified_approval(self):
        approved = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REF": "refs/heads/main",
            "KI_HELDOUT_APPROVAL_CONFIRMED": "true",
            "KI_HELDOUT_ENV_REVIEWER_VERIFIED": "true",
        }
        self.assertTrue(suite_runner.heldout_authorized(True, approved))

    def test_controlled_execution_denies_each_missing_approval_condition(self):
        approved = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REF": "refs/heads/main",
            "KI_HELDOUT_APPROVAL_CONFIRMED": "true",
            "KI_HELDOUT_ENV_REVIEWER_VERIFIED": "true",
        }
        for key, value in (
            ("GITHUB_ACTIONS", "false"),
            ("GITHUB_EVENT_NAME", "pull_request"),
            ("GITHUB_REF", "refs/heads/feature/test"),
            ("KI_HELDOUT_APPROVAL_CONFIRMED", "false"),
            ("KI_HELDOUT_ENV_REVIEWER_VERIFIED", "false"),
        ):
            with self.subTest(key=key):
                denied = {**approved, key: value}
                self.assertFalse(suite_runner.heldout_authorized(True, denied))
        self.assertFalse(suite_runner.heldout_authorized(False, approved))
        with mock.patch.dict("os.environ", {}, clear=True), \
                mock.patch.object(suite_runner, "verify_test_import_safety", side_effect=AssertionError("must not load tests")), \
                mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(suite_runner.main(["--suite", "heldout"]), 2)

    def test_protected_environment_requires_reviewers_and_branch_restriction(self):
        safe = {
            "name": "rag-heldout-evaluation",
            "protection_rules": [{"type": "required_reviewers", "reviewer_count": 1, "prevent_self_review": True}],
            "deployment_branch_policy": {"protected_branches": True, "custom_branch_policies": False},
        }
        result = suite_runner.validate_environment_payload(safe)
        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["self_review"], "PREVENTED")
        for unsafe in (
            {**safe, "protection_rules": []},
            {**safe, "protection_rules": [{"type": "required_reviewers", "reviewer_count": 0}]},
            {**safe, "protection_rules": [{"type": "required_reviewers", "reviewer_count": 1}]},
            {**safe, "protection_rules": [{"type": "required_reviewers", "reviewer_count": 1, "prevent_self_review": False}]},
            {**safe, "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": False}},
            {**safe, "name": "wrong-environment"},
        ):
            with self.subTest(payload=unsafe), self.assertRaises(suite_runner.SuiteIsolationError):
                suite_runner.validate_environment_payload(unsafe)

    def test_temporary_synthetic_controlled_case_executes_only_after_mock_approval(self):
        executed: list[str] = []

        def test_synthetic_fixture(case):
            fixture = {"query": "synthetic CI retry", "split": "evaluation"}
            case.assertEqual(fixture["split"], "evaluation")
            executed.append("ran")

        SyntheticFixtureCase = type("SyntheticFixtureCase", (unittest.TestCase,), {
            "__module__": "tests.synthetic_fixture",
            "__qualname__": "SyntheticFixtureCase",
            "test_synthetic_fixture": test_synthetic_fixture,
        })
        case = SyntheticFixtureCase("test_synthetic_fixture")
        classifications = {case.id(): "controlled"}
        denied, _ = suite_runner.select_test_cases([case], classifications, "controlled", authorized=False)
        self.assertEqual(denied, [])
        self.assertEqual(executed, [])
        selected, _ = suite_runner.select_test_cases([case], classifications, "controlled", authorized=True)
        result = unittest.TextTestRunner(stream=io.StringIO()).run(unittest.TestSuite(selected))
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(executed, ["ran"])


class RoutineWorkflowContractTests(unittest.TestCase):
    def test_ci_routes_python_tests_through_standard_runner_and_keeps_required_jobs(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        reusable = (ROOT / ".github/workflows/reusable-python-ci.yml").read_text(encoding="utf-8")
        self.assertIn("test_runner: ki-unittest", ci)
        self.assertIn('runner == "ki-unittest"', reusable)
        for job in ("python-tests", "postgres-rls", "security", "site-contract", "container-build", "terraform-validate", "validate"):
            self.assertIn(f"  {job}:", ci)

    def test_controlled_workflow_is_dispatch_only_and_explicitly_gated(self):
        workflow = (ROOT / ".github/workflows/controlled-rag-evaluation.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotRegex(workflow, r"(?m)^\s+(push|pull_request|schedule|workflow_run|workflow_call):")
        self.assertIn("default: false", workflow)
        self.assertIn("confirm_heldout", workflow)
        self.assertIn("rag-heldout-evaluation", workflow)
        self.assertIn("--suite heldout", workflow)

    def test_routine_test_runner_does_not_invoke_evaluator_cli(self):
        runner = (ROOT / "scripts/run_ki_test_suite.py").read_text(encoding="utf-8")
        self.assertIn('"--suite", "standard"', (ROOT / ".github/workflows/reusable-python-ci.yml").read_text(encoding="utf-8"))
        self.assertNotIn("evaluate_synthetic_rag.py", runner)
        self.assertNotIn("validate_rag_metric_contract.py", runner)


class FrozenArtifactIntegrityTests(unittest.TestCase):
    def test_dataset_and_historical_report_hashes_are_checked_as_bytes_only(self):
        hashes = suite_runner.verify_frozen_artifact_hashes(ROOT)
        self.assertEqual(hashes["dataset_sha256"], "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9")
        self.assertEqual(hashes["historical_report_sha256"], "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6")

    def test_byte_hash_verification_does_not_parse_json_records(self):
        with mock.patch.object(suite_runner.json, "loads", side_effect=AssertionError("must remain byte-only")):
            result = suite_runner.verify_frozen_artifact_hashes(ROOT)
        self.assertEqual(result["dataset_sha256"], "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9")

    def test_development_split_evaluation_uses_only_temporary_synthetic_records(self):
        from scripts.knowledge_retrieval import build_index
        from tests.test_knowledge_retrieval import record_for

        development = record_for("synthetic development deploy readiness marker", key="ci-development")
        heldout = record_for("synthetic held-out project control marker", key="ci-heldout")
        split_fixtures = [
            {"split": "development", "record": development},
            {"split": "evaluation", "record": heldout},
        ]
        development_records = [item["record"] for item in split_fixtures if item["split"] == "development"]
        index = build_index(
            development_records,
            tenant_id="synthetic-tenant-001",
            repository_id="synthetic-org/synthetic-repo",
        )

        self.assertEqual(index.statistics["chunk_count"], 1)
        self.assertEqual(len(index.search("development deploy readiness", top_k=5)), 1)
        heldout_document_id = heldout["manifest"]["document_versions"][0]["document_id"]
        self.assertNotIn(heldout_document_id, {chunk.document_id for chunk in index._chunks})


if __name__ == "__main__":
    unittest.main()
