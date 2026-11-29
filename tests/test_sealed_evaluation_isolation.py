"""Regression guards keeping frozen evaluation records out of routine CI."""

from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from scripts import evaluate_independent_rag_v2 as benchmark
from scripts import evaluate_synthetic_rag as legacy_evaluator
from scripts import validate_independent_rag_dataset as dataset
from scripts import validate_rag_metric_contract as metric_contract
from scripts import validate_synthetic_evaluation as legacy_validator


ROOT = Path(__file__).resolve().parents[1]


class SealedEvaluationIsolationTests(unittest.TestCase):
    def test_development_parser_never_json_decodes_opaque_other_partition_line(self):
        development_line = b'{"project_id":"DEVOBS","query_text":"synthetic dev","split":"development"}'
        opaque_line = b"opaque sealed fixture bytes; deliberately not JSON \xff"
        original = dataset.parse_json_bytes
        decoded: list[bytes] = []

        def parse_only_development(raw: bytes, error_code: str):
            self.assertNotEqual(raw, opaque_line)
            decoded.append(raw)
            return original(raw, error_code)

        with mock.patch.object(dataset, "parse_json_bytes", side_effect=parse_only_development):
            rows = dataset.parse_development_jsonl(
                development_line + b"\n" + opaque_line + b"\n",
                "queries",
                expected_total=2,
            )
        self.assertEqual(rows, [{"project_id": "DEVOBS", "query_text": "synthetic dev", "split": "development"}])
        self.assertEqual(decoded, [development_line])

    def test_v2_loader_indexes_only_development_records(self):
        with mock.patch.object(dataset, "parse_jsonl_bytes", side_effect=AssertionError("full JSONL parser called")), \
                mock.patch.object(dataset, "validate_dataset_bytes", side_effect=AssertionError("full dataset validator called")):
            bundle = benchmark.load_dataset_bundle()
        self.assertEqual(len(bundle["queries"]), 80)
        self.assertEqual(len(bundle["corpus"]), 120)
        self.assertEqual({row["split"] for row in bundle["queries"]}, {"development"})
        self.assertEqual({row["split"] for row in bundle["corpus"]}, {"development"})
        self.assertFalse({"corpus_bytes", "query_bytes", "manifest_bytes"} & set(bundle))

    def test_v2_default_semantic_validator_denies_before_file_reads(self):
        with mock.patch.object(dataset, "_read_regular_file", side_effect=AssertionError("frozen input read")):
            with self.assertRaises(dataset.DatasetValidationError) as raised:
                dataset.validate_dataset_paths()
        self.assertEqual(raised.exception.code, "sealed_evaluation_disabled")

    def test_v1_evaluation_cli_denies_before_file_reads(self):
        stderr = io.StringIO()
        with mock.patch.object(legacy_evaluator, "_read_local_file", side_effect=AssertionError("frozen input read")), \
                contextlib.redirect_stderr(stderr):
            result = legacy_evaluator.main([])
        self.assertEqual(result, 2)
        self.assertIn("sealed_evaluation_disabled", stderr.getvalue())

    def test_metric_contract_cli_denies_before_historical_record_parsing(self):
        stderr = io.StringIO()
        with mock.patch.object(metric_contract, "_read_bounded_regular_file", side_effect=AssertionError("frozen input read")), \
                contextlib.redirect_stderr(stderr):
            result = metric_contract.main()
        self.assertEqual(result, 2)
        self.assertIn("sealed_evaluation_disabled", stderr.getvalue())

    def test_legacy_validator_requires_explicit_paths_and_denies_frozen_paths(self):
        with self.assertRaises(SystemExit) as missing:
            legacy_validator.main([])
        self.assertEqual(missing.exception.code, 2)

        args = [
            "--corpus", str(legacy_validator.DEFAULT_CORPUS),
            "--queries", str(legacy_validator.DEFAULT_QUERIES),
            "--manifest", str(legacy_validator.DEFAULT_MANIFEST),
        ]
        with mock.patch.object(legacy_validator, "_read_regular", side_effect=AssertionError("frozen input read")):
            self.assertEqual(legacy_validator.main(args), 1)

    def test_normal_ci_keeps_full_unittest_discovery_and_no_heldout_executor(self):
        workflows = ROOT / ".github" / "workflows"
        ci = (workflows / "ci.yml").read_text(encoding="utf-8")
        reusable = (workflows / "reusable-python-ci.yml").read_text(encoding="utf-8")
        self.assertIn("  push:", ci)
        self.assertIn("  pull_request:", ci)
        self.assertIn("test_runner: unittest", ci)
        self.assertIn("test_path: tests", ci)
        self.assertIn('"unittest", "pytest", "none"', reusable)
        self.assertIn('"unittest", "discover"', reusable)
        self.assertIn('"discover", "-s", str(path), "-v"', reusable)

        forbidden = (
            "scripts/run_ki_test_suite.py",
            "--suite heldout",
            "scripts/evaluate_synthetic_rag.py",
            "scripts/evaluate_independent_rag_v2.py",
            "scripts/validate_independent_rag_dataset.py",
            "scripts/validate_rag_metric_contract.py",
        )
        for workflow in sorted(workflows.glob("*.yml")) + sorted(workflows.glob("*.yaml")):
            source = workflow.read_text(encoding="utf-8")
            for marker in forbidden:
                with self.subTest(workflow=workflow.name, marker=marker):
                    self.assertNotIn(marker, source)
        self.assertFalse((workflows / "controlled-rag-evaluation.yml").exists())

    def test_legacy_tests_use_the_synthetic_fixture_builder(self):
        for relative in (
            "tests/test_rag_evaluation_engine.py",
            "tests/test_synthetic_evaluation.py",
            "tests/test_rag_metric_contract.py",
        ):
            source = (ROOT / relative).read_text(encoding="utf-8")
            with self.subTest(path=relative):
                self.assertIn("build_synthetic_v1_dataset", source)

    def test_gateway_implementation_is_not_a_dependency_of_isolation(self):
        source = (ROOT / "scripts/evaluate_independent_rag_v2.py").read_text(encoding="utf-8")
        self.assertNotIn("evaluate_knowledge_decision_gateway", source)


if __name__ == "__main__":
    unittest.main()
