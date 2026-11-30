"""Exercise the workspace contract with independently generated fixtures."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import export_ki_development_workspace as exporter  # noqa: E402
import validate_ki_development_workspace as validator  # noqa: E402


class WorkspaceTests(unittest.TestCase):
    commit = "a" * 40
    queries = "development-queries.jsonl"
    chunks = "development-chunks.jsonl"
    counts = {queries: 80, chunks: 120}

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.output = self.root / "workspace"
        self.pins = {}
        for name, count in self.counts.items():
            self.fixture(name, count)

    def fixture(self, name, count, split="development"):
        rows = [{"id": f"fixture-{i}", "split": split, "text": f"independent fixture {i}"}
                for i in range(count)]
        data = "".join(json.dumps(row) + "\n" for row in rows).encode()
        (self.inputs / name).write_bytes(data)
        self.pins[name] = hashlib.sha256(data).hexdigest()

    def export(self, target=None):
        exporter.export_workspace(str(self.inputs), str(target or self.output), self.commit, self.pins)

    def validate(self, target=None):
        validator.validate_workspace(str(target or self.output), self.commit, self.pins)

    def test_deterministic_export_and_manifest_schema(self):
        other = self.root / "same"
        self.export()
        self.export(other)
        self.validate()
        self.validate(other)
        for name in (*self.counts, "manifest.json"):
            self.assertEqual((self.output / name).read_bytes(), (other / name).read_bytes())
        manifest = json.loads((self.output / "manifest.json").read_bytes())
        self.assertEqual(manifest, {
            "format_version": 1, "access_policy_version": 1, "source_commit": self.commit,
            "scope": "synthetic_fixture", "artifact_count": 2, "record_count": 200,
            "artifacts": {name: {"sha256": self.pins[name], "record_count": count}
                          for name, count in self.counts.items()},
        })
        contract = json.loads((ROOT / "knowledge/evaluation/development_workspace.json").read_bytes())
        schema = json.loads((ROOT / "knowledge/evaluation/development_workspace.schema.json").read_bytes())
        self.assertEqual(set(schema["required"]), manifest.keys())
        self.assertFalse(schema["additionalProperties"])
        self.assertFalse(schema["properties"]["artifacts"]["additionalProperties"])
        self.assertFalse(schema["$defs"]["artifact"]["additionalProperties"])
        for key in ("format_version", "access_policy_version"):
            self.assertEqual(schema["properties"][key]["const"], contract[key])
        self.assertEqual(contract["manifest_path"], "manifest.json")
        self.assertEqual(contract["production_artifact_status"], validator.PENDING)
        self.assertEqual(set(contract["artifacts"]), self.counts.keys())
        for name, count in self.counts.items():
            rules = schema["properties"]["artifacts"]["properties"][name]["allOf"]
            self.assertEqual(rules[1]["properties"]["record_count"]["const"], count)
            self.assertEqual(contract["artifacts"][name]["record_count"], count)

    def test_missing_inputs_and_unexpected_files_are_denied_before_reads(self):
        for name in (".git", ".env", "transcript.json", "synthetic_queries.jsonl"):
            with self.subTest(name=name):
                extra = self.inputs / name
                if name == ".git":
                    extra.mkdir()
                else:
                    extra.touch()
                with patch.object(exporter, "load_artifacts") as read:
                    with self.assertRaisesRegex(validator.WorkspaceError, "missing or unexpected"):
                        self.export()
                    read.assert_not_called()
                if name == ".git":
                    extra.rmdir()
                else:
                    extra.unlink()
        (self.inputs / self.chunks).unlink()
        with self.assertRaisesRegex(validator.WorkspaceError, "missing or unexpected"):
            self.export()
        self.assertFalse(self.output.exists())

    def test_partition_count_and_duplicate_field_rejection(self):
        self.fixture(self.queries, 79)
        with self.assertRaisesRegex(validator.WorkspaceError, "record count"):
            self.export()
        self.fixture(self.queries, 80)
        target = self.inputs / self.queries
        original = target.read_bytes()
        for old, new, error in (
            (b'"development"', b'"sealed_evaluation"', "partition"),
            (b'"split":', b'"split":"development","split":', "invalid synthetic"),
        ):
            with self.subTest(error=error):
                data = original.replace(old, new, 1)
                target.write_bytes(data)
                self.pins[self.queries] = hashlib.sha256(data).hexdigest()
                with self.assertRaisesRegex(validator.WorkspaceError, error):
                    self.export()
        self.assertFalse(self.output.exists())

    def test_fingerprints_checked_before_parsing_and_frozen_pins_denied(self):
        with (self.inputs / self.chunks).open("ab") as stream:
            stream.write(b"tampered bytes")
        with patch.object(validator, "check_records") as decode:
            with self.assertRaisesRegex(validator.WorkspaceError, "fingerprint"):
                self.export()
            decode.assert_not_called()
        for digest in validator.FROZEN_DIGESTS:
            self.pins[self.chunks] = digest
            with patch.object(exporter, "directory") as open_directory:
                with self.assertRaisesRegex(validator.WorkspaceError, "frozen"):
                    self.export()
                open_directory.assert_not_called()

    def test_validator_rejects_forged_manifest_and_tampered_artifact(self):
        self.export()
        manifest = self.output / "manifest.json"
        approved = manifest.read_bytes()
        changed = json.loads(approved)
        for key, value in (("scope", "sealed_evaluation"), ("artifact_count", True),
                           ("source_commit", "b" * 40), ("artifacts", {"../escape": {}})):
            with self.subTest(key=key):
                manifest.write_text(json.dumps(changed | {key: value}))
                with self.assertRaisesRegex(validator.WorkspaceError, "manifest"):
                    self.validate()
        artifact = self.output / self.queries
        data = artifact.read_bytes().replace(b"independent", b"counterfeit", 1)
        artifact.write_bytes(data)
        manifest.write_bytes(approved)
        with self.assertRaisesRegex(validator.WorkspaceError, "fingerprint"):
            self.validate()
        forged_pins = self.pins | {self.queries: hashlib.sha256(data).hexdigest()}
        manifest.write_bytes(validator.manifest_bytes(self.commit, forged_pins))
        with self.assertRaisesRegex(validator.WorkspaceError, "manifest"):
            self.validate()

    def test_linked_files_and_directory_paths_are_denied(self):
        source = self.inputs / self.queries
        backup = self.root / "fixture"
        source.rename(backup)
        source.symlink_to(backup)
        with self.assertRaisesRegex(validator.WorkspaceError, "unlinked"):
            self.export()
        source.unlink()
        os.link(backup, source)
        with self.assertRaisesRegex(validator.WorkspaceError, "unlinked"):
            self.export()
        backup.unlink()
        linked = self.root / "linked"
        linked.symlink_to(self.inputs, target_is_directory=True)
        with self.assertRaises(OSError):
            self.export(linked / "workspace")
        with self.assertRaisesRegex(validator.WorkspaceError, "traversal"):
            self.export(f"{self.root}/inputs/../workspace")
        with self.assertRaisesRegex(validator.WorkspaceError, "outside the checkout"):
            self.export(ROOT / "workspace")

    def test_existing_destination_and_partial_exports_are_denied(self):
        self.output.mkdir()
        marker = self.output / "keep"
        marker.write_bytes(b"existing directory")
        with self.assertRaisesRegex(validator.WorkspaceError, "already exists"):
            self.export()
        self.assertEqual(marker.read_bytes(), b"existing directory")
        output = self.root / "interrupted"
        with patch.object(exporter, "manifest_bytes", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.export(output)
        with self.assertRaisesRegex(validator.WorkspaceError, "missing or unexpected"):
            self.validate(output)
        self.export(self.root / "complete")
        complete = self.root / "complete"
        manifest = complete / "manifest.json"
        manifest.write_bytes(manifest.read_bytes()[:-2])
        with self.assertRaisesRegex(validator.WorkspaceError, "manifest"):
            self.validate(complete)
        (complete / ".git").mkdir()
        with self.assertRaisesRegex(validator.WorkspaceError, "unexpected"):
            self.validate(complete)

    def test_cli_requires_synthetic_opt_in_and_checks_pins(self):
        options = ["--source-commit", self.commit, "--queries-sha256", self.pins[self.queries],
                   "--chunks-sha256", self.pins[self.chunks]]
        for module, operands in ((exporter, [str(self.inputs), str(self.output)]),
                                 (validator, [str(self.output)])):
            with self.subTest(module=module.__name__), redirect_stdout(io.StringIO()):
                with patch.object(sys, "argv", ["workspace", *operands]), redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(module.main(), 1)
                    self.assertIn(validator.PENDING, err.getvalue())
                with patch.object(sys, "argv", ["workspace", *operands, "--synthetic", *options]):
                    self.assertEqual(module.main(), 0)


class RuntimeIsolationEvidenceTests(unittest.TestCase):
    def test_runtime_status_requires_all_nine_controls_and_cleanup(self):
        path = ROOT / "knowledge/evaluation/development_workspace.json"
        contract = json.loads(path.read_bytes())
        evidence = contract["runtime_isolation_evidence"]
        results = evidence["controls"]
        self.assertEqual(set(results), {
            "read_only_inputs", "dedicated_output", "checkout_exclusion", "git_history_exclusion",
            "credential_exclusion", "network_denial", "non_root_identity", "resource_limits",
            "clean_environment_and_termination",
        })
        self.assertLessEqual(set(results.values()), {"PASS", "FAIL", "NOT_RUN"})
        self.assertIn(evidence["cleanup"], {"PASS", "FAIL", "NOT_RUN"})
        self.assertEqual(evidence["scope"], "independent_synthetic_canaries")
        self.assertRegex(evidence["source_commit"], r"^[0-9a-f]{40}$")
        self.assertRegex(evidence["canary_sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(
            evidence["image"]["reference"],
            r"^docker[.]io/library/python:3[.]12[.][0-9]+-slim-bookworm@sha256:[0-9a-f]{64}$",
        )
        self.assertEqual(evidence["image"]["platform"], "linux/amd64")
        if results["resource_limits"] == "PASS":
            limits = evidence["resource_limits"]
            self.assertEqual(limits["observed"], limits["declared"])
        controls_verified = all(value == "PASS" for value in results.values())
        expected_status = (
            "VERIFIED_RUNTIME_ISOLATION"
            if controls_verified and evidence["cleanup"] == "PASS"
            else "RUNTIME_ISOLATION_UNVERIFIED"
        )
        self.assertEqual(contract["runtime_isolation_status"], expected_status)
        self.assertEqual(contract["production_artifact_status"], validator.PENDING)


class RealArtifactHandoffTests(unittest.TestCase):
    def setUp(self):
        self.handoff = {
            "handoff_version": 1,
            "scope": "real_development_artifact_handoff",
            "partition": "development",
            "source_version": "fixture-version",
            "source_commit": "c" * 40,
            "custodian_id": "fixture-custodian",
            "provenance_reference": "fixture-provenance",
            "owner_approval_reference": "fixture-reference",
            "artifacts": {
                "development-queries.jsonl": {"record_count": 80, "sha256": "a" * 64},
                "development-chunks.jsonl": {"record_count": 120, "sha256": "b" * 64},
            },
        }
        self.fixture_pin = self.metadata_digest(self.handoff)

    @staticmethod
    def metadata_digest(handoff):
        return hashlib.sha256(json.dumps(handoff, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def check(self, handoff, pin, reference="fixture-reference"):
        validator.check_real_artifact_handoff(
            handoff, reviewed_sha256=pin, reviewed_approval_reference=reference,
        )

    def test_metadata_binding_has_no_artifact_access_or_mode_change(self):
        schema = json.loads((ROOT / "knowledge/evaluation/development_workspace.schema.json").read_bytes())
        config = json.loads((ROOT / "knowledge/evaluation/development_workspace.json").read_bytes())
        definition = schema["$defs"]["real_artifact_handoff"]
        self.assertEqual(set(definition["required"]), self.handoff.keys())
        self.assertEqual(definition["properties"]["scope"]["const"], self.handoff["scope"])
        self.assertEqual(config["real_artifact_handoff"]["scope"], self.handoff["scope"])
        self.assertFalse(definition["additionalProperties"])
        with patch.object(validator, "read_file") as read, patch.object(validator, "directory") as directory:
            self.check(self.handoff, self.fixture_pin)
            read.assert_not_called()
            directory.assert_not_called()
        self.assertEqual(config["supported_scope"], "synthetic_fixture")
        self.assertEqual(config["production_artifact_status"], validator.PENDING)

    def test_missing_and_inconsistent_metadata_fails_even_with_matching_fixture_pin(self):
        invalid = [
            {name: value for name, value in self.handoff.items() if name != required}
            for required in self.handoff
        ]
        invalid.extend(self.handoff | {field: value} for field, value in (
            ("partition", "sealed_evaluation"), ("scope", "synthetic_fixture"),
            ("handoff_version", True), ("source_commit", "c" * 39),
            ("custodian_id", ""), ("provenance_reference", "fixture\nreference"),
        ))
        artifacts = self.handoff["artifacts"]
        query = artifacts["development-queries.jsonl"]
        chunks = artifacts["development-chunks.jsonl"]
        for payloads in (
            {"development-queries.jsonl": query},
            {"../development-queries.jsonl": query, "development-chunks.jsonl": chunks},
            artifacts | {"development-queries.jsonl": query | {"record_count": 79}},
            artifacts | {"development-queries.jsonl": query | {"record_count": True}},
            artifacts | {"development-chunks.jsonl": chunks | {"sha256": query["sha256"]}},
            artifacts | {"development-queries.jsonl": query | {"sha256": next(iter(validator.FROZEN_DIGESTS))}},
        ):
            invalid.append(self.handoff | {"artifacts": payloads})
        for example in invalid:
            with self.subTest(fields=example.keys()), self.assertRaises(validator.WorkspaceError):
                self.check(example, self.metadata_digest(example))

    def test_valid_shape_requires_independently_matching_owner_binding(self):
        for pin, reference in ((None, "fixture-reference"), (self.fixture_pin, None),
                               (self.fixture_pin, "different-fixture-reference"),
                               ("0" * 64, "fixture-reference")):
            with self.subTest(pin=pin), self.assertRaisesRegex(validator.WorkspaceError, validator.PENDING):
                self.check(self.handoff, pin, reference)
        artifacts = self.handoff["artifacts"]
        changed_artifacts = {
            **artifacts,
            "development-queries.jsonl": artifacts["development-queries.jsonl"] | {"sha256": "d" * 64},
        }
        for field, value in (("artifacts", changed_artifacts), ("custodian_id", "other-custodian"),
                             ("source_version", "other-version"), ("source_commit", "d" * 40),
                             ("provenance_reference", "other-provenance")):
            with self.subTest(field=field), self.assertRaisesRegex(validator.WorkspaceError, validator.PENDING):
                self.check(self.handoff | {field: value}, self.fixture_pin)
