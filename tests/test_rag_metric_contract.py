"""Regression tests for the versioned KI RAG metric contract."""

from __future__ import annotations

import copy
import contextlib
import hashlib
import io
import json
import math
import pathlib
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from unittest import mock

from scripts.evaluate_synthetic_rag import (
    RAGEvaluationError,
    assess_metric_target,
    compute_precision_contract_metrics,
    evaluate_dataset_bytes,
    render_report,
)
from scripts.validate_rag_metric_contract import (
    EXPECTED_DATASET_SHA256,
    MetricContractError,
    _matches_historical_report_except_runtime_python_version,
    build_contract_review_report,
    load_contract,
    validate_metric_contract,
)
from scripts import validate_rag_metric_contract as metric_contract_cli
from tests.fixtures.knowledge.legacy_rag_synthetic import build_synthetic_v1_dataset


ROOT = pathlib.Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "knowledge/evaluation/metric_contract.json"
SCHEMA_PATH = ROOT / "knowledge/evaluation/metric_contract.schema.json"
BASELINE_PATH = ROOT / "knowledge/evaluation/reports/ki3-baseline.json"


def _query(query_id: str, relevant: list[str], answerability: str = "ANSWERABLE") -> dict:
    return {
        "query_id": query_id,
        "project_id": "DEVOBS",
        "split": "evaluation",
        "expected_relevant_chunk_ids": relevant,
        "expected_answerability": answerability,
    }


def _chunk(chunk_id: str, project: str = "DEVOBS", split: str = "evaluation") -> dict:
    return {"chunk_id": chunk_id, "project_id": project, "split": split}


def _row(query_id: str, chunks: list[str], project: str = "DEVOBS", split: str = "evaluation") -> dict:
    return {
        "query_id": query_id,
        "project_id": project,
        "split": split,
        "retrieved_chunk_ids": chunks,
        "status": "COMPLETED",
        "invalid_result_count": 0,
        "duplicate_result_count": 0,
        "retrieval_error_count": 0,
    }


class PrecisionFeasibilityTests(unittest.TestCase):
    def test_hand_calculated_fixed_k_bounds_and_normalization(self):
        queries = [_query("q1", ["a"]), _query("q2", ["b"])]
        corpus = [_chunk("a"), _chunk("b"), *[_chunk(x) for x in "wxyz"]]
        rows = [_row("q1", ["a"]), _row("q2", ["w", "x", "y", "z"])]

        result = compute_precision_contract_metrics(queries, corpus, rows, k=5, split="evaluation")

        self.assertAlmostEqual(result["measured_macro_precision_at_k"], 0.1)
        self.assertAlmostEqual(result["oracle_macro_precision_at_k"], 0.2)
        self.assertAlmostEqual(result["normalized_precision_at_k"], 0.5)
        self.assertAlmostEqual(result["micro_precision_at_k"], 0.2)
        self.assertEqual(result["theoretical_upper_bound"], result["oracle_macro_precision_at_k"])
        self.assertEqual(result["query_count"], 2)

    def test_unanswerable_queries_remain_in_macro_denominator(self):
        queries = [_query("answerable", ["a"]), _query("unanswerable", [], "UNANSWERABLE")]
        corpus = [_chunk("a"), _chunk("false-positive")]
        rows = [_row("answerable", ["a"]), _row("unanswerable", ["false-positive"])]

        result = compute_precision_contract_metrics(queries, corpus, rows, k=5, split="evaluation")

        self.assertEqual(result["query_count"], 2)
        self.assertEqual(result["unanswerable_query_count"], 1)
        self.assertAlmostEqual(result["measured_macro_precision_at_k"], 0.1)
        self.assertAlmostEqual(result["oracle_macro_precision_at_k"], 0.1)
        self.assertAlmostEqual(result["normalized_precision_at_k"], 1.0)

    def test_zero_oracle_denominator_is_explicitly_undefined(self):
        queries = [_query("u", [], "UNANSWERABLE")]
        corpus = [_chunk("irrelevant")]
        rows = [_row("u", [])]

        result = compute_precision_contract_metrics(queries, corpus, rows, k=5, split="evaluation")

        self.assertEqual(result["oracle_macro_precision_at_k"], 0.0)
        self.assertIsNone(result["normalized_precision_at_k"])
        self.assertEqual(result["normalization_status"], "UNDEFINED_ZERO_ORACLE_DENOMINATOR")

    def test_exact_fraction_is_reported_for_feasibility_review(self):
        queries = [_query("q1", ["a"]), _query("q2", ["b"]), _query("q3", [], "UNANSWERABLE")]
        corpus = [_chunk("a"), _chunk("b")]
        rows = [_row("q1", ["a"]), _row("q2", []), _row("q3", [])]
        result = compute_precision_contract_metrics(queries, corpus, rows, k=5, split="evaluation")
        self.assertEqual(result["theoretical_upper_bound_exact"], "2/15")
        self.assertEqual(result["normalized_precision_exact"], "1/2")

    def test_empty_query_population_fails_closed(self):
        with self.assertRaises(RAGEvaluationError):
            compute_precision_contract_metrics([], [], [], k=5, split="evaluation")

    def test_project_scoped_relevance_rejects_foreign_chunk(self):
        queries = [_query("q", ["foreign"])]
        corpus = [_chunk("foreign", project="CINEFORGE_AI")]
        rows = [_row("q", [], project="DEVOBS")]

        with self.assertRaises(RAGEvaluationError):
            compute_precision_contract_metrics(queries, corpus, rows, k=5, split="evaluation", project_id="DEVOBS")

    def test_project_scoped_oracle_ignores_other_project_population(self):
        queries = [
            _query("devobs", ["d"]),
            {**_query("cineforge", ["c"]), "project_id": "CINEFORGE_AI"},
        ]
        corpus = [_chunk("d"), _chunk("c", project="CINEFORGE_AI")]
        rows = [_row("devobs", ["d"]), _row("cineforge", ["c"], project="CINEFORGE_AI")]
        result = compute_precision_contract_metrics(
            queries, corpus, rows, k=5, split="evaluation", project_id="DEVOBS"
        )
        self.assertEqual(result["query_count"], 1)
        self.assertEqual(result["theoretical_upper_bound_exact"], "1/5")
        self.assertEqual(result["normalized_precision_at_k"], 1.0)

    def test_foreign_project_or_split_retrieval_is_rejected(self):
        queries = [_query("q", ["a"])]
        corpus = [_chunk("a"), _chunk("foreign", project="CINEFORGE_AI"), _chunk("old", split="development")]
        for chunk_id in ("foreign", "old"):
            with self.subTest(chunk_id=chunk_id), self.assertRaises(RAGEvaluationError):
                compute_precision_contract_metrics(
                    queries, corpus, [_row("q", [chunk_id])], k=5, split="evaluation", project_id="DEVOBS"
                )

    def test_duplicate_and_missing_retrieval_evidence_is_rejected(self):
        queries = [_query("q", ["a"])]
        corpus = [_chunk("a")]
        for rows in ([], [_row("q", ["a", "a"])], [_row("q", ["missing"])], [_row("q", ["a"]), _row("q", ["a"]) ]):
            with self.subTest(rows=rows), self.assertRaises(RAGEvaluationError):
                compute_precision_contract_metrics(queries, corpus, rows, k=5, split="evaluation")

    def test_macro_and_micro_aggregation_are_distinct(self):
        queries = [_query("q1", ["a"]), _query("q2", ["b"])]
        corpus = [_chunk("a"), _chunk("b"), _chunk("x"), _chunk("y"), _chunk("z")]
        rows = [_row("q1", ["a"]), _row("q2", ["x", "y", "z"])]

        result = compute_precision_contract_metrics(queries, corpus, rows, k=5, split="evaluation")

        self.assertAlmostEqual(result["measured_macro_precision_at_k"], 0.1)
        self.assertAlmostEqual(result["micro_precision_at_k"], 0.25)
        self.assertNotEqual(result["measured_macro_precision_at_k"], result["micro_precision_at_k"])

    def test_target_at_theoretical_boundary_is_feasible(self):
        result = assess_metric_target("precision_at_5", 0.2, 0.2)
        self.assertEqual(result["status"], "FEASIBLE")

    def test_fractional_bound_uses_exact_rational_comparison(self):
        upper = Fraction(1, 3)
        self.assertEqual(assess_metric_target("precision_at_5", 0.3333333333333, upper)["status"], "FEASIBLE")
        self.assertEqual(assess_metric_target("precision_at_5", 0.3333333333334, upper)["status"], "INVALID_TARGET")

    def test_target_above_theoretical_bound_is_invalid(self):
        result = assess_metric_target("precision_at_5", 0.8, 0.15652173913043478)
        self.assertEqual(result["status"], "INVALID_TARGET")
        self.assertEqual(result["reason"], "TARGET_EXCEEDS_THEORETICAL_UPPER_BOUND")

    def test_normalized_target_with_zero_oracle_is_invalid(self):
        result = assess_metric_target("normalized_precision_at_5", 0.95, 1.0, oracle_precision=0.0)
        self.assertEqual(result["status"], "INVALID_TARGET")
        self.assertEqual(result["reason"], "ZERO_ORACLE_DENOMINATOR")
        generic = assess_metric_target("normalized_precision_at_k", 0.95, 1.0, oracle_precision=0.0)
        self.assertEqual(generic["status"], "INVALID_TARGET")

    def test_invalid_and_nonfinite_targets_are_rejected(self):
        for value in (-0.01, 1.01, math.nan, math.inf, True):
            with self.subTest(value=value):
                self.assertEqual(
                    assess_metric_target("recall_at_5", value, 1.0)["status"], "INVALID_TARGET"
                )


class VersionedContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        cls.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_checked_in_contract_validates_and_remains_pending(self):
        self.assertIsNone(validate_metric_contract(self.contract, self.schema, EXPECTED_DATASET_SHA256))
        self.assertEqual(load_contract(CONTRACT_PATH), self.contract)
        self.assertEqual(self.contract["approval_status"], "PENDING_HUMAN_REVIEW")
        self.assertFalse(self.contract["proposed_acceptance"]["active"])

    def test_unknown_contract_version_is_rejected(self):
        contract = copy.deepcopy(self.contract)
        contract["contract_version"] = "rag-metrics-v99"
        with self.assertRaises(MetricContractError):
            validate_metric_contract(contract, self.schema, EXPECTED_DATASET_SHA256)

    def test_formula_edit_without_new_contract_revision_is_rejected(self):
        contract = copy.deepcopy(self.contract)
        contract["metrics"][0]["formula"] = "incorrect alternate formula"
        with self.assertRaisesRegex(MetricContractError, "integrity"):
            validate_metric_contract(contract, self.schema, EXPECTED_DATASET_SHA256)

    def test_unpinned_schema_edit_is_rejected(self):
        schema = copy.deepcopy(self.schema)
        schema["properties"]["schema_version"]["const"] = 2
        with self.assertRaisesRegex(MetricContractError, "schema_integrity"):
            validate_metric_contract(self.contract, schema, EXPECTED_DATASET_SHA256)

    def test_missing_human_approval_field_fails_closed(self):
        contract = copy.deepcopy(self.contract)
        del contract["approval_status"]
        with self.assertRaises(MetricContractError):
            validate_metric_contract(contract, self.schema, EXPECTED_DATASET_SHA256)

    def test_claimed_approval_cannot_activate_this_contract(self):
        contract = copy.deepcopy(self.contract)
        contract["approval_status"] = "APPROVED"
        with self.assertRaises(MetricContractError):
            validate_metric_contract(contract, self.schema, EXPECTED_DATASET_SHA256)

    def test_changed_dataset_checksum_is_rejected(self):
        with self.assertRaises(MetricContractError):
            validate_metric_contract(self.contract, self.schema, "0" * 64)

    def test_historical_report_is_unchanged_and_still_below_target(self):
        original = BASELINE_PATH.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        self.assertEqual(digest, "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6")
        self.assertEqual(self.contract["historical_contract_reference"]["recorded_acceptance_status"], "BELOW_TARGET")
        self.assertEqual(BASELINE_PATH.read_bytes(), original)

    def test_historical_reproduction_normalizes_only_runtime_python_version(self):
        evaluation = {"runtime": {"python_version": "3.12.0"}, "synthetic_fixture": True}
        raw = render_report(evaluation).encode("utf-8")
        self.assertTrue(_matches_historical_report_except_runtime_python_version(evaluation, raw))
        evaluation["runtime"]["python_version"] = "3.15.2"
        self.assertTrue(_matches_historical_report_except_runtime_python_version(evaluation, raw))
        evaluation["synthetic_fixture"] = False
        self.assertFalse(_matches_historical_report_except_runtime_python_version(evaluation, raw))

    def test_review_report_does_not_activate_proposed_criteria(self):
        corpus_bytes, query_bytes, manifest_bytes = build_synthetic_v1_dataset()
        manifest = json.loads(manifest_bytes)
        dataset_sha256 = manifest["dataset_sha256"]
        queries = [json.loads(line) for line in query_bytes.splitlines()]
        corpus = [json.loads(line) for line in corpus_bytes.splitlines()]
        with mock.patch("scripts.evaluate_synthetic_rag.APPROVED_DATASET_SHA256", dataset_sha256):
            evaluation = evaluate_dataset_bytes(corpus_bytes, query_bytes, manifest_bytes)
        evaluation["acceptance_status"] = "BELOW_TARGET"
        contract = copy.deepcopy(self.contract)
        contract["dataset"]["sha256"] = dataset_sha256
        synthetic_history = b"synthetic historical-report fixture; no frozen report parsed"
        synthetic_historical_evidence = {
            "report_sha256": hashlib.sha256(synthetic_history).hexdigest(),
            "acceptance_status": "BELOW_TARGET",
            "failed_quality_gates": ["precision_at_5"],
            "failed_query_count": 1,
            "recorded_precision_at_5_target": 0.8,
            "recorded_precision_at_5_outcome": "BELOW_TARGET",
            "recorded_precision_at_5_maximum_attainable": 0.2,
        }
        with mock.patch.object(metric_contract_cli, "EXPECTED_DATASET_SHA256", dataset_sha256), \
                mock.patch.object(metric_contract_cli, "verify_historical_report", return_value=synthetic_historical_evidence), \
                mock.patch.object(metric_contract_cli, "_matches_historical_report_except_runtime_python_version", return_value=True):
            report = build_contract_review_report(
                contract, dataset_sha256, queries, corpus, evaluation, synthetic_history,
            )
        encoded = json.dumps(report, sort_keys=True, separators=(",", ":"))
        self.assertEqual(report["contract_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(report["historical_evidence"]["acceptance_status"], "BELOW_TARGET")
        self.assertEqual(report["historical_target_feasibility"]["status"], "INVALID_TARGET")
        self.assertEqual(report["query_count"], 128)
        self.assertEqual(report["corpus_chunk_count"], 192)
        self.assertEqual(report["precision_normalization"]["query_count"], 92)
        self.assertEqual(set(report["precision_normalization_by_project"]), {"CINEFORGE_AI", "DEVOBS"})
        self.assertEqual(
            report["precision_normalization_by_project"]["CINEFORGE_AI"]["classification"],
            "SYNTHETIC_ONLY_NOT_RUNTIME_VERIFIED",
        )
        self.assertIn("PENDING_HUMAN_REVIEW", encoded)

    def test_cli_emits_pending_contract_without_rewriting_history(self):
        original = BASELINE_PATH.read_bytes()
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/validate_rag_metric_contract.py")],
            cwd=ROOT,
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"sealed_access_approval_required", result.stderr)
        repeated = subprocess.run(
            [sys.executable, str(ROOT / "scripts/validate_rag_metric_contract.py")],
            cwd=ROOT,
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(repeated.returncode, 2)
        self.assertEqual(result.stdout, repeated.stdout)
        self.assertEqual(hashlib.sha256(BASELINE_PATH.read_bytes()).hexdigest(), hashlib.sha256(original).hexdigest())

    def test_cli_reports_only_a_fixed_validation_code(self):
        with tempfile.TemporaryDirectory() as directory:
            target = pathlib.Path(directory) / "target.json"
            target.write_text("synthetic", encoding="utf-8")
            link = pathlib.Path(directory) / "contract.json"
            link.symlink_to(target)
            stderr = io.StringIO()
            stdout = io.StringIO()
            with (
                mock.patch.object(metric_contract_cli, "CONTRACT_PATH", link),
                mock.patch.dict(metric_contract_cli.os.environ, {
                    "GITHUB_ACTIONS": "true",
                    "GITHUB_EVENT_NAME": "workflow_dispatch",
                    "GITHUB_REF": "refs/heads/main",
                    "KI_HELDOUT_APPROVAL_CONFIRMED": "true",
                    "KI_HELDOUT_ENV_REVIEWER_VERIFIED": "true",
                }, clear=True),
                contextlib.redirect_stderr(stderr),
                contextlib.redirect_stdout(stdout),
            ):
                result = metric_contract_cli.main(["--confirm-sealed-evaluation"])
            self.assertEqual(result, 2)
            self.assertEqual(stderr.getvalue(), "RAG metric contract validation failed: contract_unavailable\n")
            self.assertEqual(stdout.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
