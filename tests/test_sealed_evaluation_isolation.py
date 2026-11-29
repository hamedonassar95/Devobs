"""Routine-CI guards for opaque sealed records and development-only evaluation."""

from __future__ import annotations

import io
import unittest
from pathlib import Path
from unittest import mock

from scripts import evaluate_independent_rag_v2 as benchmark
from scripts import validate_independent_rag_dataset as dataset
from scripts.evaluate_knowledge_decision_gateway import parse_development_jsonl
from scripts import run_ki_test_suite as suite_runner


ROOT = Path(__file__).resolve().parents[1]


class SealedEvaluationIsolationTests(unittest.TestCase):
    def test_development_parser_never_json_decodes_opaque_sealed_lines(self):
        development_line = b'{"project_id":"DEVOBS","query_text":"synthetic dev","split":"development"}'
        sealed_line = b"opaque sealed fixture bytes that are deliberately not JSON \xff"
        original = dataset.parse_json_bytes
        decoded: list[bytes] = []

        def parse_only_development(raw: bytes, error_code: str):
            self.assertNotEqual(raw, sealed_line)
            decoded.append(raw)
            return original(raw, error_code)

        with mock.patch.object(dataset, "parse_json_bytes", side_effect=parse_only_development):
            rows = parse_development_jsonl(
                development_line + b"\n" + sealed_line + b"\n", "queries", expected_total=2,
            )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["split"], "development")
        self.assertEqual(decoded, [development_line])

    def test_routine_v2_loader_uses_development_records_only(self):
        with mock.patch.object(dataset, "parse_jsonl_bytes", side_effect=AssertionError("full split parser called")), \
                mock.patch.object(dataset, "validate_dataset_bytes", side_effect=AssertionError("full validator called")):
            bundle = benchmark.load_dataset_bundle()
        self.assertEqual(len(bundle["queries"]), 80)
        self.assertEqual(len(bundle["corpus"]), 120)
        self.assertEqual({row["split"] for row in bundle["queries"]}, {"development"})
        self.assertEqual({row["split"] for row in bundle["corpus"]}, {"development"})
        self.assertFalse({"corpus_bytes", "query_bytes", "manifest_bytes"} & set(bundle))

    def test_path_validator_denies_sealed_deserialization_before_file_reads(self):
        with mock.patch.object(dataset, "_read_regular_file", side_effect=AssertionError("sealed bytes read")):
            with self.assertRaises(dataset.DatasetValidationError) as raised:
                dataset.validate_dataset_paths(environment={})
        self.assertEqual(raised.exception.code, "sealed_validation_approval_required")

    def test_heldout_suite_denies_missing_approval_before_inventory_or_data_access(self):
        with mock.patch.object(suite_runner, "verify_test_import_safety", side_effect=AssertionError("inventory loaded")), \
                mock.patch.object(suite_runner, "verify_frozen_artifact_hashes", side_effect=AssertionError("artifacts read")):
            self.assertEqual(suite_runner.main(["--suite", "heldout"]), 2)

    def test_approved_controlled_mode_still_fails_closed_without_an_executor(self):
        approved = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REF": "refs/heads/main",
            "KI_HELDOUT_APPROVAL_CONFIRMED": "true",
            "KI_HELDOUT_ENV_REVIEWER_VERIFIED": "true",
        }
        stderr = io.StringIO()
        with mock.patch.dict("os.environ", approved, clear=True), \
                mock.patch.object(suite_runner, "verify_test_import_safety", side_effect=AssertionError("inventory loaded")), \
                mock.patch.object(suite_runner, "verify_frozen_artifact_hashes", side_effect=AssertionError("artifact bytes read")), \
                mock.patch("sys.stderr", stderr):
            self.assertEqual(suite_runner.main([
                "--suite", "heldout", "--confirm-heldout-evaluation",
            ]), 2)
        self.assertEqual(stderr.getvalue(), "KI test suite isolation failed: heldout_executor_not_configured\n")

    def test_all_test_cases_are_pinned_and_routine_classification_is_complete(self):
        files, test_ids, _modules = suite_runner.build_test_inventory()
        self.assertEqual(len(files), suite_runner.EXPECTED_TEST_FILE_COUNT)
        self.assertEqual(suite_runner.test_files_digest(files), suite_runner.EXPECTED_TEST_FILES_SHA256)
        classifications = suite_runner.classify_test_ids(test_ids, suite_runner.EXPECTED_TEST_INVENTORY_SHA256)
        self.assertEqual(len(classifications), suite_runner.EXPECTED_TEST_CASE_COUNT)
        self.assertEqual(set(classifications.values()), {"standard"})
        self.assertEqual(suite_runner.verify_test_import_safety(), len(files))

    def test_all_triggered_workflows_keep_sealed_evaluation_out_of_standard_ci(self):
        workflow_root = ROOT / ".github" / "workflows"
        ci = (workflow_root / "ci.yml").read_text(encoding="utf-8")
        reusable = (workflow_root / "reusable-python-ci.yml").read_text(encoding="utf-8")
        controlled_path = workflow_root / "controlled-rag-evaluation.yml"
        controlled = controlled_path.read_text(encoding="utf-8")

        self.assertIn("test_runner: ki-unittest", ci)
        self.assertIn('runner == "ki-unittest"', reusable)
        self.assertIn('"standard"', reusable)
        self.assertIn("workflow_dispatch:", controlled)
        self.assertIn("confirm_heldout", controlled)
        self.assertIn("rag-heldout-evaluation", controlled)
        self.assertIn("prevent_self_review", controlled)

        forbidden = (
            "scripts/evaluate_independent_rag_v2.py",
            "scripts/validate_independent_rag_dataset.py",
            "--suite heldout",
        )
        for path in sorted(workflow_root.glob("*.yml")) + sorted(workflow_root.glob("*.yaml")):
            if path == controlled_path:
                continue
            content = path.read_text(encoding="utf-8")
            for marker in forbidden:
                with self.subTest(workflow=path.name, marker=marker):
                    self.assertNotIn(marker, content)

    def test_push_pr_reusable_and_secondary_triggers_do_not_dispatch_sealed_jobs(self):
        workflows = [
            path for path in (ROOT / ".github/workflows").glob("*")
            if path.suffix in {".yml", ".yaml"} and path.name != "controlled-rag-evaluation.yml"
        ]
        dangerous = ("evaluate_independent_rag_v2.py", "validate_independent_rag_dataset.py", "--suite heldout")
        for path in workflows:
            source = path.read_text(encoding="utf-8")
            if any(trigger in source for trigger in ("pull_request_target:", "workflow_run:", "workflow_call:")):
                for marker in dangerous:
                    with self.subTest(workflow=path.name, marker=marker):
                        self.assertNotIn(marker, source)

    def test_legacy_frozen_test_modules_use_synthetic_fixtures(self):
        engine = (ROOT / "tests/test_rag_evaluation_engine.py").read_text(encoding="utf-8")
        validator = (ROOT / "tests/test_synthetic_evaluation.py").read_text(encoding="utf-8")
        metric = (ROOT / "tests/test_rag_metric_contract.py").read_text(encoding="utf-8")
        self.assertIn("build_synthetic_v1_dataset", engine)
        self.assertIn("build_synthetic_v1_dataset", validator)
        self.assertIn("build_synthetic_v1_dataset", metric)
        self.assertNotIn("CORPUS_PATH.read_bytes()", validator)
        self.assertNotIn("QUERIES_PATH.read_bytes()", validator)
        self.assertNotIn("synthetic_queries.jsonl\").read_text", metric)
        self.assertNotIn("synthetic_corpus.jsonl\").read_text", metric)


if __name__ == "__main__":
    unittest.main()
