"""Behavioral checks using throwaway policy files and synthetic targets."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_evaluation_access_policy as access  # noqa: E402


class EvaluationAccessPolicyTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.allowed = "source/example.py"
        self.restricted = "fixtures/synthetic.jsonl"
        self.unlisted = "source/unlisted.py"
        self.policy_path = self.root / access.POLICY_PATH
        self.policy_path.parent.mkdir(parents=True)
        self.policy = {
            "schema_version": 1,
            "sealed_v2_status": "EXPOSED_NOT_INDEPENDENT",
            "allowed_files": [self.allowed],
            "restricted_files": [self.restricted],
        }
        self.write_policy()
        for name in (self.allowed, self.restricted, self.unlisted):
            target = self.root / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(b"synthetic test bytes\n")

    def write_policy(self, **updates):
        self.policy_path.write_text(json.dumps(self.policy | updates), encoding="utf-8")

    def run_check(self, *paths):
        output = io.StringIO()
        with patch.object(access, "ROOT", self.root), patch.object(
            sys, "argv", ["check_evaluation_access_policy.py", "--", *paths]
        ), contextlib.redirect_stdout(output):
            result = access.main()
        return result, output.getvalue().strip()

    def test_only_the_policy_is_read_for_allowed_and_restricted_checks(self):
        original_read = Path.read_text

        def policy_only(path, *args, **kwargs):
            self.assertEqual(path, self.policy_path)
            return original_read(path, *args, **kwargs)

        with patch.object(Path, "read_text", policy_only), patch.object(
            Path, "read_bytes", side_effect=AssertionError("target bytes read")
        ):
            self.assertEqual(self.run_check(self.allowed), (0, "ALLOWED: 1 explicit file path(s)"))
            self.assertEqual(self.run_check(self.allowed, self.restricted),
                             (1, "DENIED: argument 2: restricted file"))

    def test_unlisted_paths_and_directories_are_denied(self):
        for path in (self.unlisted, "source", self.allowed.upper()):
            with self.subTest(path=path):
                self.assertEqual(self.run_check(path)[0], 1)

    def test_ambiguous_paths_are_denied_before_filesystem_access(self):
        for path in (
            "/source/example.py", "./source/example.py", "source//example.py",
            "source/../source/example.py", "source/./example.py", "source/example.py/",
            "source\\example.py", "C:example.py", "source/example.py:stream",
            "source/*.py", "source/example.py ", "source/example.py.", "source/CON.py",
            "source/%65xample.py", "source/\u212a.py", "source/\x00.py", "",
        ):
            with self.subTest(path=path), patch.object(
                access, "regular_file", wraps=access.regular_file
            ) as metadata:
                self.assertEqual(self.run_check(path), (1, "DENIED: argument 1: invalid path specification"))
                metadata.assert_called_once()

    def test_invalid_policy_fails_closed(self):
        for updates in (
            {"schema_version": True}, {"sealed_v2_status": "INDEPENDENT"},
            {"unexpected": True}, {"allowed_files": []}, {"restricted_files": "fixtures"},
            {"scopes": {"AI_INFRASTRUCTURE": {"project": "DEVOBS", "status": "PENDING"}}},
            {"allowed_files": [self.restricted.upper()]}, {"allowed_files": ["../source.py"]},
            {"allowed_files": ["fixtures"]}, {"allowed_files": [self.allowed] * 2},
            {"allowed_files": [".git/config"]}, {"restricted_files": [None]},
        ):
            with self.subTest(updates=updates):
                self.write_policy(**updates)
                self.assertEqual(self.run_check(self.allowed), (1, "DENIED: invalid or unreadable policy"))
        for invalid in ('{"schema_version": 1, "schema_version": 1}', "{"):
            self.policy_path.write_text(invalid, encoding="utf-8")
            self.assertEqual(self.run_check(self.allowed)[0], 1)
        self.policy_path.unlink()
        self.assertEqual(self.run_check(self.allowed)[0], 1)

    def test_missing_and_non_regular_allowlisted_targets_are_denied(self):
        target = self.root / self.allowed
        target.unlink()
        self.assertEqual(self.run_check(self.allowed)[0], 1)
        target.mkdir()
        self.assertEqual(self.run_check(self.allowed)[0], 1)

    def test_linked_files_and_parent_symlink_escape_are_denied(self):
        target = self.root / self.allowed
        target.unlink()
        target.symlink_to(self.root / self.restricted)
        self.assertEqual(self.run_check(self.allowed), (1, "DENIED: argument 1: linked path"))
        target.unlink()
        os.link(self.root / self.restricted, target)
        self.assertEqual(self.run_check(self.allowed)[0], 1)
        target.unlink()
        target.parent.rename(self.root / "old-source")
        with tempfile.TemporaryDirectory() as outside:
            (Path(outside) / target.name).write_bytes(b"synthetic outside file")
            target.parent.symlink_to(outside, target_is_directory=True)
            self.assertEqual(self.run_check(self.allowed), (1, "DENIED: argument 1: linked path"))

    def test_workspace_amendment_uses_literal_paths_and_denies_missing_files(self):
        approved_policy = access.ROOT / access.POLICY_PATH
        allowed, restricted = access.load_policy(approved_policy)
        additions = (
            "scripts/export_ki_development_workspace.py",
            "scripts/validate_ki_development_workspace.py",
            "knowledge/evaluation/development_workspace.schema.json",
            "knowledge/evaluation/development_workspace.json",
            "tests/test_ki_development_workspace.py",
            "docs/knowledge/DEVELOPMENT_ONLY_WORKSPACE.md",
            "scripts/check_agent_spec.py",
            "scripts/check_action_pins.py",
        )
        self.assertTrue(allowed.isdisjoint(restricted))
        self.write_policy(allowed_files=sorted(allowed), restricted_files=sorted(restricted))

        existing = self.root / "README.md"
        existing.write_bytes(b"synthetic approved input")
        self.assertEqual(self.run_check("README.md"), (0, "ALLOWED: 1 explicit file path(s)"))
        for entry in additions:
            with self.subTest(entry=entry):
                self.assertIn(entry, allowed)
                self.assertEqual(self.run_check(entry), (1, "DENIED: argument 1: path metadata unavailable"))
        for entry in restricted:
            with self.subTest(entry=entry):
                self.assertEqual(self.run_check(entry), (1, "DENIED: argument 1: restricted file"))
        self.assertEqual(self.run_check("scripts"), (1, "DENIED: argument 1: file is outside the allowlist"))
        self.assertEqual(self.run_check("scripts/*"), (1, "DENIED: argument 1: invalid path specification"))

    def test_policy_symlink_is_denied(self):
        other = self.policy_path.rename(self.root / "other.json")
        self.policy_path.symlink_to(other)
        self.assertEqual(self.run_check(self.allowed), (1, "DENIED: invalid or unreadable policy"))

    def test_access_checks_preserve_synthetic_history_fingerprints(self):
        target = self.root / self.restricted
        before = hashlib.sha256(target.read_bytes()).hexdigest()
        self.assertEqual(self.run_check(self.restricted)[0], 1)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), before)

    context = access.ApprovalContext("hamedonassar95/Devobs", "a" * 40, "DEVOBS")

    def grant(self, path, operation, **fields):
        return {"repository": self.context.repository, "revision": self.context.revision,
                "project": self.context.project, "path": path, "operation": operation} | fields

    def scoped_check(self, path, operation, *, context=None, execution=None):
        access.check_scoped_access(self.root, path, operation,
                                   context=self.context if context is None else context,
                                   execution=execution)

    def execution_bundle(self, path):
        return {"cwd": "source", "runtime_digest": "sha256:" + "a" * 64,
                "dependency_digests": ["sha256:" + "b" * 64],
                "argv": ["synthetic-python", path], "inputs": [path], "outputs": []}

    def test_v1_and_empty_v2_preserve_legacy_reads_and_deny_scoped_operations(self):
        for updates in ({}, {"schema_version": 2, "grants": []}):
            self.write_policy(**updates)
            self.assertEqual(self.run_check(self.allowed), (0, "ALLOWED: 1 explicit file path(s)"))
            self.assertEqual(self.run_check(self.unlisted)[0], 1)
            for operation in access.OPERATIONS:
                with self.subTest(updates=updates, operation=operation), self.assertRaises(access.PolicyError):
                    bundle = self.execution_bundle(self.allowed) if operation == "EXECUTE" else None
                    self.scoped_check(self.allowed, operation, execution=bundle)

    def test_scoped_operations_and_context_are_exact(self):
        self.write_policy(schema_version=2, grants=[self.grant(self.unlisted, "READ"),
                                                    self.grant(self.allowed, "MODIFY")])
        self.scoped_check(self.unlisted, "READ")
        self.scoped_check(self.allowed, "MODIFY")
        self.assertEqual(self.run_check(self.unlisted)[0], 1)
        for path, operation in ((self.unlisted, "MODIFY"), (self.unlisted, "CREATE"),
                                (self.allowed, "READ"), (self.allowed, "EXECUTE"),
                                (self.unlisted.upper(), "READ"), (self.unlisted, "read"),
                                ("source/unknown.py", "READ")):
            with self.subTest(path=path, operation=operation), self.assertRaises(access.PolicyError):
                bundle = self.execution_bundle(path) if operation == "EXECUTE" else None
                self.scoped_check(path, operation, execution=bundle)
        for context in (access.ApprovalContext("other/Devobs", "a" * 40, "DEVOBS"),
                        access.ApprovalContext(self.context.repository, "b" * 40, "DEVOBS"),
                        access.ApprovalContext(self.context.repository, "a" * 40, "CINEFORGE_AI"),
                        vars(self.context)):
            with self.subTest(context=context), self.assertRaises(access.PolicyError):
                self.scoped_check(self.unlisted, "READ", context=context)

    def test_scoped_validation_rejects_a_linked_workspace_root(self):
        self.write_policy(schema_version=2, grants=[self.grant(self.allowed, "READ")])
        alias = self.root / "linked-workspace"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(access.PolicyError, "invalid or unreadable policy"):
            access.check_scoped_access(alias, self.allowed, "READ", context=self.context)

    def test_scoped_validation_rejects_unsafe_workspace_ancestry_before_policy_read(self):
        self.write_policy(schema_version=2, grants=[self.grant(self.allowed, "READ")])
        alias = self.root / "linked-parent"
        alias.symlink_to(self.root.parent, target_is_directory=True)
        for root in (alias / self.root.name, self.root / ".." / self.root.name):
            with self.subTest(root=root), patch.object(
                Path, "read_text", side_effect=AssertionError("policy read through unsafe root")
            ) as read:
                with self.assertRaisesRegex(access.PolicyError, "invalid or unreadable policy"):
                    access.check_scoped_access(root, self.allowed, "READ", context=self.context)
                read.assert_not_called()

    def test_scoped_creation_checks_absent_leaf_without_creating_it(self):
        path = "source/new.py"
        target = self.root / path
        self.write_policy(schema_version=2, grants=[self.grant(path, "CREATE"),
                                                    self.grant("missing/new.py", "CREATE")])
        self.scoped_check(path, "CREATE")
        self.assertFalse(target.exists())
        with self.assertRaisesRegex(access.PolicyError, "metadata unavailable"):
            self.scoped_check("missing/new.py", "CREATE")
        target.symlink_to(self.root / "nonexistent")
        with self.assertRaisesRegex(access.PolicyError, "already exists"):
            self.scoped_check(path, "CREATE")
        target.unlink()
        target.touch()
        with self.assertRaisesRegex(access.PolicyError, "already exists"):
            self.scoped_check(path, "CREATE")
        target.parent.rename(self.root / "old-source")
        target.parent.symlink_to(self.root / "old-source", target_is_directory=True)
        with self.assertRaisesRegex(access.PolicyError, "linked path"):
            self.scoped_check(path, "CREATE")

    def test_scoped_restricted_paths_and_aliases_are_denied_before_target_metadata(self):
        for path in (self.restricted, self.restricted.upper(), "fixtures", self.restricted + "/child",
                     "source/../" + self.restricted, ".git/config", "source/.env.local"):
            for operation in access.OPERATIONS:
                with self.subTest(path=path, operation=operation):
                    self.write_policy(schema_version=2, grants=[])
                    with patch.object(Path, "lstat", autospec=True, side_effect=Path.lstat) as metadata:
                        with self.assertRaisesRegex(access.PolicyError, "restricted|invalid path|protected"):
                            self.scoped_check(path, operation)
                    self.assertEqual([call.args[0] for call in metadata.call_args_list], [
                        *reversed(self.root.parents), self.root, self.root / "knowledge",
                        self.policy_path.parent, self.policy_path,
                    ])
            self.write_policy(schema_version=2, grants=[self.grant(path, "READ")])
            self.assertEqual(self.run_check(self.allowed), (1, "DENIED: invalid or unreadable policy"))

    def test_scoped_grants_reject_ambiguous_or_unknown_fields(self):
        grant = self.grant(self.allowed, "READ")
        for grants in (None, [grant, grant], [grant | {"operation": "READ_WRITE"}],
                       [grant | {"approved": True}], [grant | {"revision": "main"}],
                       [grant | {"project": "CINEFORGE_AI"}],
                       [grant, self.grant(self.allowed.upper(), "MODIFY")],
                       [grant, self.grant(self.allowed + "/child", "CREATE")],
                       [self.grant(access.POLICY_PATH, "MODIFY")],
                       [self.grant(self.allowed, "EXECUTE")]):
            with self.subTest(grants=grants):
                self.write_policy(schema_version=2, grants=grants)
                self.assertEqual(self.run_check(self.allowed), (1, "DENIED: invalid or unreadable policy"))

    def test_execution_checks_full_bundle_and_transitive_grants_without_dispatch(self):
        path = self.allowed
        output = "source/report.json"
        bundle = self.execution_bundle(path) | {
            "inputs": [path, self.unlisted], "outputs": [{"path": output, "operation": "CREATE"}],
        }
        execution = self.grant(path, "EXECUTE", execution=bundle)
        grants = [execution, self.grant(path, "READ"), self.grant(self.unlisted, "READ"),
                  self.grant(output, "CREATE")]
        self.write_policy(schema_version=2, grants=grants)
        read_text = Path.read_text

        def read_policy_only(target, **kwargs):
            self.assertEqual(target, self.policy_path)
            return read_text(target, **kwargs)

        with (patch.object(Path, "read_text", read_policy_only),
              patch.object(Path, "read_bytes", side_effect=AssertionError("target bytes read")),
              patch.object(os, "system", side_effect=AssertionError("operation dispatched")),
              patch("subprocess.Popen", side_effect=AssertionError("operation dispatched"))):
            self.scoped_check(path, "EXECUTE", execution=bundle)
        self.assertFalse((self.root / output).exists())
        for changes in ({"cwd": "."}, {"runtime_digest": "sha256:" + "c" * 64},
                        {"dependency_digests": []}, {"argv": bundle["argv"] + ["--extra"]},
                        {"inputs": [path]}, {"outputs": []}):
            with self.subTest(changes=changes), self.assertRaisesRegex(access.PolicyError, "no matching"):
                self.scoped_check(path, "EXECUTE", execution=bundle | changes)
        for incomplete in (grants[:-1], grants[:2] + grants[3:]):
            self.write_policy(schema_version=2, grants=incomplete)
            with self.assertRaisesRegex(access.PolicyError, "no matching"):
                self.scoped_check(path, "EXECUTE", execution=bundle)
        restricted_bundle = bundle | {"inputs": [path, self.restricted]}
        self.write_policy(schema_version=2, grants=[execution | {"execution": restricted_bundle}])
        with self.assertRaisesRegex(access.PolicyError, "invalid or unreadable policy"):
            self.scoped_check(path, "EXECUTE", execution=restricted_bundle)

    def test_execution_read_and_modify_of_same_path_require_separate_grants(self):
        bundle = self.execution_bundle(self.allowed) | {
            "outputs": [{"path": self.allowed, "operation": "MODIFY"}],
        }
        grants = [self.grant(self.allowed, "EXECUTE", execution=bundle), self.grant(self.allowed, "READ")]
        self.write_policy(schema_version=2, grants=grants)
        with self.assertRaisesRegex(access.PolicyError, "no matching"):
            self.scoped_check(self.allowed, "EXECUTE", execution=bundle)
        self.write_policy(schema_version=2, grants=grants + [self.grant(self.allowed, "MODIFY")])
        self.scoped_check(self.allowed, "EXECUTE", execution=bundle)
