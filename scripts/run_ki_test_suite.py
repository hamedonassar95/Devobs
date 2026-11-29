#!/usr/bin/env python3
"""Run the pinned standard or owner-approved KI unittest suite."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import json
import os
import stat
import sys
import unittest
from pathlib import Path
from typing import Mapping, Sequence

try:
    from scripts.knowledge_evaluation_access import sealed_access_authorized
except ModuleNotFoundError:  # Direct script invocation from scripts/.
    from knowledge_evaluation_access import sealed_access_authorized


ROOT = Path(__file__).resolve().parents[1]
TEST_ROOT = ROOT / "tests"
EXPECTED_TEST_FILE_COUNT = 202
EXPECTED_TEST_FILES_SHA256 = "de8fa159f230d8b8ceafdee9137dac00460c405ad5768e59f05fa094d1b9a733"
EXPECTED_TEST_CASE_COUNT = 2300
EXPECTED_TEST_INVENTORY_SHA256 = "863677b8d9f26e3e1074000af88acd483c25d641528ccc0c4ec6bbeb534cfd84"
EXPECTED_DATASET_SHA256 = "f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9"
EXPECTED_HISTORICAL_REPORT_SHA256 = "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6"
EXPECTED_V2_DATASET_SHA256 = "9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e"
EXPECTED_V2_DEVELOPMENT_REPORT_SHA256 = "979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38"
MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
MAX_ENVIRONMENT_BYTES = 64 * 1024
ENVIRONMENT_NAME = "rag-heldout-evaluation"

SENSITIVE_TEST_MODULES = {
    "tests.test_rag_evaluation_engine": {"RAGEvaluationMetricsTests", "RAGEvaluationEngineTests"},
    "tests.test_synthetic_evaluation": {"SyntheticEvaluationDatasetTests"},
    "tests.test_rag_metric_contract": {"PrecisionFeasibilityTests", "VersionedContractTests"},
    "tests.test_independent_rag_dataset": {"IndependentDatasetTests"},
    "tests.test_independent_rag_v2_benchmark": {"IndependentRagV2BenchmarkTests"},
    "tests.test_knowledge_decision_evaluation": {"KnowledgeDecisionEvaluationTests"},
    "tests.test_ki_test_suite_isolation": {
        "SuiteClassificationTests", "ApprovalBoundaryTests",
        "RoutineWorkflowContractTests", "FrozenArtifactIntegrityTests",
    },
    "tests.test_sealed_evaluation_isolation": {"SealedEvaluationIsolationTests"},
}
CONTROLLED_TEST_CLASSES: set[tuple[str, str]] = set()
CONTROLLED_BY_DEFAULT_CLASSES: set[tuple[str, str]] = set()
STANDARD_TEST_CLASSES = {
    (module, class_name)
    for module, classes in SENSITIVE_TEST_MODULES.items()
    for class_name in classes
}
STANDARD_TEST_CLASSES.update({
    ("tests.test_ki_test_suite_isolation", "SuiteClassificationTests"),
    ("tests.test_ki_test_suite_isolation", "ApprovalBoundaryTests"),
    ("tests.test_ki_test_suite_isolation", "RoutineWorkflowContractTests"),
    ("tests.test_ki_test_suite_isolation", "FrozenArtifactIntegrityTests"),
})
CONTROLLED_TEST_IDS: set[str] = set()
STANDARD_VERSIONED_CONTRACT_TEST_IDS = {
    "tests.test_rag_metric_contract.VersionedContractTests.test_checked_in_contract_validates_and_remains_pending",
    "tests.test_rag_metric_contract.VersionedContractTests.test_unknown_contract_version_is_rejected",
    "tests.test_rag_metric_contract.VersionedContractTests.test_formula_edit_without_new_contract_revision_is_rejected",
    "tests.test_rag_metric_contract.VersionedContractTests.test_unpinned_schema_edit_is_rejected",
    "tests.test_rag_metric_contract.VersionedContractTests.test_missing_human_approval_field_fails_closed",
    "tests.test_rag_metric_contract.VersionedContractTests.test_claimed_approval_cannot_activate_this_contract",
    "tests.test_rag_metric_contract.VersionedContractTests.test_changed_dataset_checksum_is_rejected",
    "tests.test_rag_metric_contract.VersionedContractTests.test_historical_report_is_unchanged_and_still_below_target",
    "tests.test_rag_metric_contract.VersionedContractTests.test_historical_reproduction_normalizes_only_runtime_python_version",
    "tests.test_rag_metric_contract.VersionedContractTests.test_cli_reports_only_a_fixed_validation_code",
}
_DATA_EVALUATION_IMPORTS = {
    "scripts.evaluate_synthetic_rag",
    "scripts.validate_synthetic_evaluation",
    "scripts.validate_rag_metric_contract",
    "scripts.validate_independent_rag_dataset",
}


class SuiteIsolationError(ValueError):
    """Fixed, content-free code for an invalid test or approval boundary."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise SuiteIsolationError(code)


def _no_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            _fail("environment_json_duplicate_key")
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    _fail("environment_json_invalid")


def _canonical_test_id(test_id: str) -> str:
    if type(test_id) is not str or not test_id or len(test_id) > 512:
        _fail("test_id_invalid")
    parts = test_id.split(".")
    if len(parts) < 3 or any(not part or part in {".", ".."} for part in parts):
        _fail("test_id_invalid")
    if parts[0] != "tests":
        parts.insert(0, "tests")
    if len(parts) < 4 or parts[0] != "tests":
        _fail("test_classification_unknown")
    if any(not part.replace("_", "a").isalnum() for part in parts):
        _fail("test_id_invalid")
    return ".".join(parts)


def inventory_digest(test_ids: Sequence[str]) -> str:
    if type(test_ids) not in (list, tuple):
        _fail("test_inventory_invalid")
    canonical = [_canonical_test_id(item) for item in test_ids]
    if not canonical or len(canonical) != len(set(canonical)):
        _fail("test_inventory_duplicate")
    encoded = ("\n".join(sorted(canonical)) + "\n").encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def test_files_digest(relative_paths: Sequence[str]) -> str:
    if type(relative_paths) not in (list, tuple):
        _fail("test_file_inventory_invalid")
    if any(type(path) is not str for path in relative_paths):
        _fail("test_file_inventory_invalid")
    paths = sorted(relative_paths)
    if not paths or len(paths) != len(set(paths)) or any(
        not path.startswith("tests/") or path.startswith("tests/../") for path in paths
    ):
        _fail("test_file_inventory_invalid")
    return hashlib.sha256(("\n".join(paths) + "\n").encode("utf-8")).hexdigest()


def _test_suite(test_id: str) -> str:
    canonical = _canonical_test_id(test_id)
    parts = canonical.split(".")
    module = ".".join(parts[:-2])
    class_name = parts[-2]
    if canonical in CONTROLLED_TEST_IDS or (module, class_name) in CONTROLLED_TEST_CLASSES:
        return "controlled"
    if (module, class_name) in STANDARD_TEST_CLASSES:
        return "standard"
    if (module, class_name) in CONTROLLED_BY_DEFAULT_CLASSES:
        return "standard" if canonical in STANDARD_VERSIONED_CONTRACT_TEST_IDS else "controlled"
    if module in SENSITIVE_TEST_MODULES:
        _fail("test_classification_unknown")
    return "standard"


def classify_test_ids(test_ids: Sequence[str], expected_inventory_sha256: str) -> dict[str, str]:
    if type(expected_inventory_sha256) is not str or len(expected_inventory_sha256) != 64:
        _fail("test_inventory_pin_invalid")
    actual_digest = inventory_digest(test_ids)
    if actual_digest != expected_inventory_sha256:
        _fail("test_inventory_mismatch")
    mapping: dict[str, str] = {}
    for test_id in test_ids:
        canonical = _canonical_test_id(test_id)
        if canonical in mapping:
            _fail("test_inventory_duplicate")
        mapping[canonical] = _test_suite(canonical)
    if len(mapping) != len(test_ids):
        _fail("test_inventory_incomplete")
    return mapping


def _flatten(suite: unittest.TestSuite) -> list[unittest.case.TestCase]:
    result: list[unittest.case.TestCase] = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            result.extend(_flatten(item))
        elif isinstance(item, unittest.case.TestCase):
            if item.__class__.__name__ == "_FailedTest":
                _fail("test_module_import_failed")
            result.append(item)
        else:
            _fail("test_discovery_result_unknown")
    return result


def build_test_inventory(test_root: Path = TEST_ROOT) -> tuple[list[str], list[str], dict[str, set[str]]]:
    root = test_root.resolve(strict=True)
    if not root.is_dir():
        _fail("test_root_unavailable")
    files = sorted(root.rglob("test*.py"))
    if not files:
        _fail("test_inventory_empty")
    relative_files: list[str] = []
    test_ids: list[str] = []
    module_tests: dict[str, set[str]] = {}
    for path in files:
        try:
            if path.is_symlink() or not path.is_file() or root not in path.resolve().parents:
                _fail("test_source_path_invalid")
            relative_path = path.relative_to(root.parent).as_posix()
            relative_files.append(relative_path)
            module = "tests." + path.relative_to(root).with_suffix("").as_posix().replace("/", ".")
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=relative_path)
        except SuiteIsolationError:
            raise
        except (OSError, UnicodeError, SyntaxError):
            _fail("test_source_invalid")
        module_tests[module] = set()
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                    _fail("top_level_test_function_unclassified")
                continue
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name.startswith("test"):
                    test_id = f"{module}.{node.name}.{member.name}"
                    module_tests[module].add(test_id)
                    test_ids.append(test_id)
    if not test_ids or len(test_ids) != len(set(test_ids)):
        _fail("test_inventory_empty_or_duplicate")
    return relative_files, test_ids, module_tests


def load_test_cases_for_modules(
    test_root: Path,
    modules: Sequence[str],
    expected_module_tests: Mapping[str, set[str]],
) -> list[unittest.case.TestCase]:
    root = test_root.resolve(strict=True)
    root_text = str(root)
    repository_text = str(root.parent)
    inserted_paths: list[str] = []
    for import_path in (repository_text, root_text):
        if import_path not in sys.path:
            sys.path.insert(0, import_path)
            inserted_paths.append(import_path)
    loaded_cases: list[unittest.case.TestCase] = []
    loader = unittest.TestLoader()
    try:
        for full_module in sorted(modules):
            if not full_module.startswith("tests."):
                _fail("test_module_path_invalid")
            module_name = full_module.removeprefix("tests.")
            try:
                importlib.invalidate_caches()
                module = importlib.import_module(module_name)
            except (ImportError, OSError, RuntimeError, SyntaxError, ValueError):
                _fail("test_module_import_failed")
            module_suite = loader.loadTestsFromModule(module)
            cases = _flatten(module_suite)
            actual = {_canonical_test_id(case.id()) for case in cases}
            expected = expected_module_tests.get(full_module, set())
            if actual != expected:
                _fail("test_runtime_inventory_mismatch")
            loaded_cases.extend(cases)
    finally:
        for import_path in inserted_paths:
            try:
                sys.path.remove(import_path)
            except ValueError:
                pass
    return loaded_cases


_IMPORT_TIME_EVALUATION_CALLS = {
    "evaluate_dataset", "evaluate_dataset_bytes", "validate_dataset_bytes", "validate_dataset_paths",
}
_IMPORT_TIME_READ_CALLS = {"open", "read", "read_bytes", "read_text", "loads", "run"}
_FROZEN_DATA_MARKERS = (
    "synthetic_corpus.jsonl", "synthetic_queries.jsonl", "dataset_manifest.json",
)


def _executed_module_scope_nodes(nodes: Sequence[ast.stmt]):
    """Yield code that executes while a test module is imported, not test bodies."""
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield from node.decorator_list
            yield from node.args.defaults
            yield from (item for item in node.args.kw_defaults if item is not None)
            if node.returns is not None:
                yield node.returns
            continue
        if isinstance(node, ast.ClassDef):
            yield from node.decorator_list
            yield from node.bases
            yield from node.keywords
            yield from _executed_module_scope_nodes(node.body)
            continue
        yield node


def verify_test_import_safety(test_root: Path = TEST_ROOT) -> int:
    """Reject test modules that read/parse data as an import-time side effect."""
    root = test_root.resolve(strict=True)
    files, _test_ids, _module_tests = build_test_inventory(root)
    for path in files:
        source_path = root.parent / path
        try:
            if source_path.is_symlink() or not source_path.is_file() or root not in source_path.resolve().parents:
                _fail("test_source_path_invalid")
            tree = ast.parse(source_path.read_text(encoding="utf-8-sig"), filename=source_path.name)
        except (OSError, UnicodeError, SyntaxError):
            _fail("test_source_invalid")
        source_mentions_frozen_data = any(
            isinstance(node, ast.Constant)
            and type(node.value) is str
            and any(marker in node.value for marker in _FROZEN_DATA_MARKERS)
            for node in ast.walk(tree)
        )
        imported_data_evaluators = any(
            isinstance(node, ast.ImportFrom)
            and node.module in _DATA_EVALUATION_IMPORTS
            for node in ast.walk(tree)
        )
        module = "tests." + Path(path).relative_to("tests").with_suffix("").as_posix().replace("/", ".")
        if (source_mentions_frozen_data or imported_data_evaluators) and module not in SENSITIVE_TEST_MODULES:
            _fail("test_data_module_classification_unknown")
        if module in SENSITIVE_TEST_MODULES:
            classes = {
                node.name for node in tree.body
                if isinstance(node, ast.ClassDef)
                and any(
                    isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and member.name.startswith("test")
                    for member in node.body
                )
            }
            if not classes or not classes <= SENSITIVE_TEST_MODULES[module]:
                _fail("test_data_classification_incomplete")
        for node in _executed_module_scope_nodes(tree.body):
            for child in ast.walk(node):
                if not isinstance(child, ast.Call):
                    continue
                function = child.func
                name = function.id if isinstance(function, ast.Name) else function.attr if isinstance(function, ast.Attribute) else ""
                if name in _IMPORT_TIME_EVALUATION_CALLS or (
                    source_mentions_frozen_data and name in _IMPORT_TIME_READ_CALLS
                ):
                    _fail("test_import_time_io_or_evaluation")
    return len(files)


def heldout_authorized(confirm: bool, environment: Mapping[str, str]) -> bool:
    return sealed_access_authorized(confirm, environment)


def validate_environment_payload(payload: object) -> dict[str, str]:
    if type(payload) is not dict or payload.get("name") != ENVIRONMENT_NAME:
        _fail("environment_identity_unverified")
    rules = payload.get("protection_rules")
    if type(rules) is not list:
        _fail("environment_review_protection_unverified")
    reviewer_required = any(
        type(rule) is dict
        and rule.get("type") == "required_reviewers"
        and type(rule.get("reviewer_count")) is int
        and rule["reviewer_count"] > 0
        and rule.get("prevent_self_review") is True
        for rule in rules
    )
    branch_policy = payload.get("deployment_branch_policy")
    if not reviewer_required:
        _fail("environment_review_protection_unverified")
    if (type(branch_policy) is not dict
            or branch_policy.get("protected_branches") is not True
            or branch_policy.get("custom_branch_policies") is not False):
        _fail("environment_branch_policy_unverified")
    return {
        "environment": ENVIRONMENT_NAME,
        "reviewer_protection": "VERIFIED",
        "self_review": "PREVENTED",
        "branch_policy": "PROTECTED_BRANCHES_ONLY",
        "status": "VERIFIED",
    }


def _read_bounded_regular_file(path: Path, limit: int, error_code: str) -> bytes:
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            _fail(error_code)
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
    except SuiteIsolationError:
        raise
    except OSError:
        _fail(error_code)
    if len(raw) > limit:
        _fail(error_code)
    return raw


def read_environment_file(path: Path) -> dict[str, object]:
    raw = _read_bounded_regular_file(path, MAX_ENVIRONMENT_BYTES, "environment_metadata_unavailable")
    try:
        value = json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=_no_duplicate_pairs,
                           parse_constant=_reject_json_constant)
    except SuiteIsolationError:
        raise
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        _fail("environment_metadata_invalid")
    if type(value) is not dict:
        _fail("environment_metadata_invalid")
    return value


def verify_frozen_artifact_hashes(root: Path = ROOT) -> dict[str, str]:
    """Verify fixed V1/V2 artifacts using raw bytes only; decode no records or reports."""
    evaluation = root / "knowledge" / "evaluation"
    v1_digest = hashlib.sha256()
    for name in ("synthetic_corpus.jsonl", "synthetic_queries.jsonl"):
        raw = _read_bounded_regular_file(evaluation / name, MAX_ARTIFACT_BYTES, "frozen_dataset_bytes_unavailable")
        v1_digest.update(name.encode("ascii") + b"\0" + raw + b"\0")
    v1_dataset_sha = v1_digest.hexdigest()
    if v1_dataset_sha != EXPECTED_DATASET_SHA256:
        _fail("frozen_dataset_byte_integrity_mismatch")
    v1_report = _read_bounded_regular_file(
        evaluation / "reports" / "ki3-baseline.json", MAX_ARTIFACT_BYTES,
        "historical_report_bytes_unavailable",
    )
    v1_report_sha = hashlib.sha256(v1_report).hexdigest()
    if v1_report_sha != EXPECTED_HISTORICAL_REPORT_SHA256:
        _fail("historical_report_byte_integrity_mismatch")

    v2_corpus = _read_bounded_regular_file(
        evaluation / "v2" / "synthetic_corpus.jsonl", MAX_ARTIFACT_BYTES,
        "v2_corpus_bytes_unavailable",
    )
    v2_queries = _read_bounded_regular_file(
        evaluation / "v2" / "synthetic_queries.jsonl", MAX_ARTIFACT_BYTES,
        "v2_queries_bytes_unavailable",
    )
    v2_digest = hashlib.sha256()
    v2_digest.update(b"synthetic_corpus.jsonl\0")
    v2_digest.update(v2_corpus)
    v2_digest.update(b"\0synthetic_queries.jsonl\0")
    v2_digest.update(v2_queries)
    v2_digest.update(b"\0")
    v2_dataset_sha = v2_digest.hexdigest()
    if v2_dataset_sha != EXPECTED_V2_DATASET_SHA256:
        _fail("v2_dataset_byte_integrity_mismatch")
    v2_report = _read_bounded_regular_file(
        evaluation / "v2" / "reports" / "development-baseline.json", MAX_ARTIFACT_BYTES,
        "v2_development_report_bytes_unavailable",
    )
    v2_report_sha = hashlib.sha256(v2_report).hexdigest()
    if v2_report_sha != EXPECTED_V2_DEVELOPMENT_REPORT_SHA256:
        _fail("v2_development_report_byte_integrity_mismatch")
    return {
        "dataset_sha256": v1_dataset_sha,
        "historical_report_sha256": v1_report_sha,
        "v2_dataset_sha256": v2_dataset_sha,
        "v2_development_report_sha256": v2_report_sha,
    }


def select_test_cases(
    cases: Sequence[unittest.case.TestCase],
    classifications: Mapping[str, str],
    suite_name: str,
    *,
    authorized: bool,
) -> tuple[list[unittest.case.TestCase], dict[str, int]]:
    if suite_name not in {"standard", "controlled"}:
        _fail("suite_name_invalid")
    if suite_name == "controlled" and not authorized:
        return [], {"standard": 0, "controlled": 0}
    selected: list[unittest.case.TestCase] = []
    counts = {"standard": 0, "controlled": 0}
    for case in cases:
        test_id = _canonical_test_id(case.id())
        classification = classifications.get(test_id)
        if classification not in counts:
            _fail("test_classification_unknown")
        counts[classification] += 1
        if classification == suite_name:
            selected.append(case)
    return selected, counts


def _run_cases(cases: Sequence[unittest.case.TestCase]) -> bool:
    if not cases:
        _fail("selected_test_suite_empty")
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(cases))
    return result.wasSuccessful()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("standard", "heldout"), default="standard")
    parser.add_argument("--confirm-heldout-evaluation", action="store_true")
    parser.add_argument("--verify-environment-json", type=Path)
    args = parser.parse_args(argv)

    try:
        if args.verify_environment_json is not None:
            payload = read_environment_file(args.verify_environment_json)
            print(json.dumps(validate_environment_payload(payload), sort_keys=True))
            return 0

        authorized = heldout_authorized(args.confirm_heldout_evaluation, os.environ)
        if args.suite == "heldout" and not authorized:
            _fail("heldout_approval_required")
        if args.suite == "heldout" and not CONTROLLED_TEST_CLASSES and not CONTROLLED_TEST_IDS:
            _fail("heldout_executor_not_configured")
        if args.suite == "standard" and args.confirm_heldout_evaluation:
            _fail("approval_flag_not_valid_for_standard_suite")

        verify_test_import_safety(TEST_ROOT)
        files, ids, module_tests = build_test_inventory(TEST_ROOT)
        if len(files) != EXPECTED_TEST_FILE_COUNT or test_files_digest(files) != EXPECTED_TEST_FILES_SHA256:
            _fail("test_file_inventory_mismatch")
        classifications = classify_test_ids(ids, EXPECTED_TEST_INVENTORY_SHA256)
        if len(ids) != EXPECTED_TEST_CASE_COUNT:
            _fail("test_inventory_count_mismatch")
        hashes = verify_frozen_artifact_hashes(ROOT)
        suite_name = "controlled" if args.suite == "heldout" else "standard"
        eligible_ids = {test_id for test_id, category in classifications.items() if category == suite_name}
        modules = sorted({".".join(test_id.split(".")[:-2]) for test_id in eligible_ids})
        loaded_cases = load_test_cases_for_modules(TEST_ROOT, modules, module_tests)
        selected, _loaded_counts = select_test_cases(
            loaded_cases, classifications, suite_name, authorized=authorized,
        )
        counts = {name: sum(1 for value in classifications.values() if value == name)
                  for name in ("standard", "controlled")}
        if {_canonical_test_id(case.id()) for case in selected} != eligible_ids:
            _fail("test_suite_coverage_incomplete")
        if not selected:
            _fail("selected_test_suite_empty")
        print(json.dumps({
            "suite": suite_name,
            "test_inventory_count": len(ids),
            "test_inventory_sha256": EXPECTED_TEST_INVENTORY_SHA256,
            "standard_test_count": counts["standard"],
            "controlled_test_count": counts["controlled"],
            "executed_test_count": len(selected),
            "dataset_sha256": hashes["dataset_sha256"],
            "historical_report_sha256": hashes["historical_report_sha256"],
            "v2_dataset_sha256": hashes["v2_dataset_sha256"],
            "v2_development_report_sha256": hashes["v2_development_report_sha256"],
            "heldout_authorization": "VERIFIED" if suite_name == "controlled" else "NOT_REQUIRED",
        }, sort_keys=True), file=sys.stderr)
        return 0 if _run_cases(selected) else 1
    except SuiteIsolationError as exc:
        print(f"KI test suite isolation failed: {exc.code}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
