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
        self.root = Path(workspace.name)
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

    def test_inactive_scope_design_with_independent_synthetic_grants(self):
        # Exercise the proposed decision rules in a test-only model. The live
        # checker continues to accept only the existing schema and allowlist.
        writable = "source/writable.py"
        entrypoint = "source/safe_test.py"
        linked = "source/linked.py"
        for path in (writable, entrypoint):
            (self.root / path).write_text("synthetic\n", encoding="utf-8")
        (self.root / linked).symlink_to(self.root / self.restricted)

        grants = {
            self.allowed: {"READ"},
            writable: {"MODIFY"},
            entrypoint: {"READ", "EXECUTE"},
            self.restricted: {"READ", "MODIFY", "EXECUTE"},
            linked: {"READ"},
        }
        argv = ("python3", "-I", entrypoint)
        reviewed_inputs = frozenset({entrypoint, self.allowed})

        def allows(path, operation, *, project="DEVOBS", approved=True, merged=True, bundle=None):
            try:
                parts = access.canonical_parts(path)
                if path.casefold() == self.restricted.casefold():
                    return False
                if not approved or not merged or project != "DEVOBS" or operation not in grants.get(path, ()):
                    return False
                access.regular_file(self.root, parts)
            except (OSError, access.PolicyError):
                return False
            if operation == "EXECUTE":
                return bundle == (argv, reviewed_inputs) and all(
                    allows(item, "READ", project=project) for item in reviewed_inputs
                )
            return True

        cases = (
            ("inactive proposal", self.allowed, "READ", {"approved": False}, False),
            ("unmerged proposal", self.allowed, "READ", {"merged": False}, False),
            ("exact read grant", self.allowed, "READ", {}, True),
            ("read cannot create", self.allowed, "CREATE", {}, False),
            ("read cannot modify", self.allowed, "MODIFY", {}, False),
            ("write grant", writable, "MODIFY", {}, True),
            ("write cannot execute", writable, "EXECUTE", {}, False),
            ("global denial wins", self.restricted, "READ", {}, False),
            ("global write denial wins", self.restricted, "MODIFY", {}, False),
            ("global execution denial wins", self.restricted, "EXECUTE", {}, False),
            ("unknown path", self.unlisted, "READ", {}, False),
            ("traversal", "source/../" + self.restricted, "READ", {}, False),
            ("linked leaf", linked, "READ", {}, False),
            ("another project", self.allowed, "READ", {"project": "CINEFORGE_AI"}, False),
            ("execution without a bundle", entrypoint, "EXECUTE", {}, False),
            ("reviewed execution bundle", entrypoint, "EXECUTE", {"bundle": (argv, reviewed_inputs)}, True),
            ("unapproved extra input", entrypoint, "EXECUTE",
             {"bundle": (argv, reviewed_inputs | {self.unlisted})}, False),
            ("restricted input", entrypoint, "EXECUTE",
             {"bundle": (argv, reviewed_inputs | {self.restricted})}, False),
            ("changed argv", entrypoint, "EXECUTE", {"bundle": (argv + ("--debug",), reviewed_inputs)}, False),
        )
        for label, path, operation, context, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(allows(path, operation, **context), expected)

        reviewed_inputs |= {self.restricted}
        self.assertFalse(allows(entrypoint, "EXECUTE", bundle=(argv, reviewed_inputs)))

        self.assertEqual(self.run_check(self.allowed)[0], 0)
        for path in (writable, entrypoint, self.restricted, linked):
            with self.subTest(legacy_path=path):
                self.assertEqual(self.run_check(path)[0], 1)
