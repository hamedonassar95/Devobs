"""Exercise the workspace contract with independently generated fixtures."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
import platform
import re
from pathlib import Path
import subprocess  # nosec B404
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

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



_KI_IMAGE = (
    "docker.io/library/python:3.12.16-slim-bookworm@"
    "sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d"
)
_KI_CONTROLS = {
    "read_only_inputs", "dedicated_output", "checkout_exclusion", "git_history_exclusion",
    "credential_exclusion", "network_denial", "non_root_identity", "resource_limits",
    "clean_environment_and_termination",
}
_KI_LIMITS = {"cpu.max": "50000 100000", "memory.max": "134217728", "pids.max": "32"}

_KI_CANARY = r'''
import errno
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys

inputs, output = Path("/ki/inputs"), Path("/ki/output")
checkout, host_sentinel = map(Path, sys.argv[1:])
limits = {}
results = {}

def probe(name, test):
    try:
        results[name] = "PASS" if test() else "FAIL"
    except Exception:
        results[name] = "FAIL"

def write_denied(path):
    try:
        path.write_text("synthetic write attempt\n")
    except OSError as exc:
        return exc.errno == errno.EROFS
    return False

def read_only_inputs():
    fixture = inputs / "fixture.txt"
    return (fixture.read_text() == "independent synthetic input\n"
            and fixture.stat().st_mode & 0o002
            and os.statvfs(inputs).f_flag & os.ST_RDONLY and write_denied(fixture))

def output_only():
    (output / "marker.txt").write_text("synthetic output\n")
    return (not os.statvfs(output).f_flag & os.ST_RDONLY
            and os.statvfs("/").f_flag & os.ST_RDONLY
            and write_denied(Path("/tmp/devobs-ki-write-probe")))

def no_network():
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        return False
    routes = Path("/proc/net/route").read_text().splitlines()[1:]
    ipv6 = Path("/proc/net/ipv6_route")
    return (all(line.split()[0] == "lo" for line in routes if line.strip())
            and (not ipv6.exists() or all(line.split()[-1] == "lo"
                 for line in ipv6.read_text().splitlines() if line.strip())))

def resource_limits():
    if Path("/proc/self/cgroup").read_text().strip() != "0::/":
        return False
    for name in ("cpu.max", "memory.max", "pids.max"):
        value = (Path("/sys/fs/cgroup") / name).read_text().strip()
        if len(value) > 40 or any(char not in "0123456789 max" for char in value):
            return False
        limits[name] = value
    quota, period = map(int, limits["cpu.max"].split())
    return (quota > 0 and quota * 2 == period and limits["memory.max"] == "134217728"
            and limits["pids.max"] == "32")

def clean_env_and_termination():
    if set(os.environ) != {"PATH", "LC_ALL"} or Path.cwd() != output:
        return False
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import time; time.sleep(10)"])
    try:
        try:
            child.wait(timeout=0.2)
            return False
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait(timeout=2)
            return child.returncode == -signal.SIGTERM and not Path(f"/proc/{child.pid}").exists()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=2)

probe("read_only_inputs", read_only_inputs)
probe("dedicated_output", output_only)
probe("checkout_exclusion", lambda: not checkout.exists() and not host_sentinel.exists())
probe("git_history_exclusion", lambda: not any(path.exists() for path in (
    checkout / ".git", host_sentinel / ".git", inputs / ".git", Path("/.git")
)))
probe("credential_exclusion", lambda: "KI_HOST_ONLY_CANARY" not in os.environ and not any(
    Path(path).exists() for path in ("/run/docker.sock", "/var/run/docker.sock")
))
probe("network_denial", no_network)
probe("non_root_identity", lambda: os.geteuid() == os.getegid() == 65532)
probe("resource_limits", resource_limits)
probe("clean_environment_and_termination", clean_env_and_termination)
print(json.dumps({"controls": results, "effective_limits": limits}))
raise SystemExit(0 if set(results.values()) == {"PASS"} else 1)
'''


def _hosted_ki_lane():
    selectors = {
        "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "hamedonassar95/Devobs",
        "GITHUB_WORKFLOW": "CI", "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_HEAD_REF": "feature/ki-hosted-runtime-isolation", "GITHUB_BASE_REF": "main",
        "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_OS": "Linux", "RUNNER_ARCH": "X64",
    }
    return (sys.version_info[:2] == (3, 12) and platform.machine() == "x86_64"
            and all(os.environ.get(key) == value for key, value in selectors.items())
            and re.fullmatch(r"refs/pull/[1-9][0-9]*/merge", os.environ.get("GITHUB_REF", "")))


@unittest.skipUnless(_hosted_ki_lane(), "restricted to the KI hosted PR Python 3.12 lane")
class HostedRuntimeCanaryTests(unittest.TestCase):
    def test_hosted_runtime_isolation(self):
        evidence = {
            "controls": dict.fromkeys(_KI_CONTROLS, "NOT_RUN"),
            "cleanup": "NOT_RUN", "requested_limits": _KI_LIMITS,
            "image": _KI_IMAGE, "platform": "linux/amd64",
            "canary_sha256": hashlib.sha256(_KI_CANARY.encode()).hexdigest(),
            "configuration_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }
        try:
            for key, pattern in {
                "GITHUB_SHA": r"[0-9a-f]{40}", "GITHUB_RUN_ID": r"[0-9]+",
                "GITHUB_RUN_ATTEMPT": r"[0-9]+", "ImageOS": r"ubuntu24",
                "ImageVersion": r"[0-9.]{6,32}",
            }.items():
                value = os.environ.get(key, "")
                self.assertRegex(value, f"^{pattern}$", f"invalid runner metadata {key}")
                evidence[key] = value
            runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            self.assertFalse(runner_temp.is_relative_to(ROOT) or ROOT.is_relative_to(runner_temp))
            with tempfile.TemporaryDirectory(prefix="devobs-ki-", dir=runner_temp) as temporary:
                self.run_canaries(Path(temporary), evidence)
        finally:
            report = json.dumps(evidence, sort_keys=True)
            print("::notice title=KI hosted runtime canary::" + report)
            summary = os.environ.get("GITHUB_STEP_SUMMARY")
            if summary:
                with Path(summary).open("a", encoding="utf-8") as stream:
                    stream.write("\n### KI hosted runtime canary\n\n```json\n" + report + "\n```\n")
        self.assertEqual(set(evidence["controls"].values()), {"PASS"})
        self.assertEqual(evidence["cleanup"], "PASS")

    def run_canaries(self, root, evidence):
        config, inputs, output, sentinel = (root / entry for entry in
                                            ("config", "inputs", "output", "host-only"))
        for path in (config, inputs, output, sentinel, sentinel / ".git"):
            path.mkdir()
        inputs.chmod(0o755)
        output.chmod(0o777)
        fixture = inputs / "fixture.txt"
        fixture.write_text("independent synthetic input\n")
        fixture.chmod(0o666)
        script = inputs / "canary.py"
        script.write_text(_KI_CANARY)
        script.chmod(0o644)
        (sentinel / ".git" / "HEAD").write_text("synthetic history marker\n")
        self.assertTrue((sentinel / ".git" / "HEAD").is_file())

        def docker(*args, timeout=15):
            try:
                # All commands use fixed flags, the approved pin, or private synthetic paths.
                return subprocess.run(  # nosec B603
                    ["/usr/bin/docker", "--config", str(config), "--host", "unix:///var/run/docker.sock", *args],
                    env={"PATH": "/usr/bin:/bin", "HOME": str(config), "KI_HOST_ONLY_CANARY": "synthetic-marker"},
                    capture_output=True, text=True, check=False, timeout=timeout,
                )
            except (OSError, subprocess.TimeoutExpired):
                self.fail("local Unix Docker command unavailable or timed out")

        def checked(stage, *args, timeout=15):
            result = docker(*args, timeout=timeout)
            self.assertEqual(result.returncode, 0, f"Docker {stage} failed")
            return result.stdout.strip()

        metadata = checked("capabilities", "info", "--format",
                           "{{.ServerVersion}} {{.CgroupDriver}} {{.CgroupVersion}} "
                           "{{.CPUCfsQuota}} {{.MemoryLimit}} {{.PidsLimit}}")
        self.assertRegex(metadata, r"^[0-9.]{1,24} (systemd|cgroupfs|none) [12]( (true|false)){3}$")
        version, driver, cgroup, cpu, memory, pids = metadata.split()
        evidence["daemon"] = {"docker": version, "driver": driver, "cgroup": cgroup,
                              "supports_limits": [cpu, memory, pids]}
        self.assertTrue(driver in {"systemd", "cgroupfs"} and cgroup == "2"
                        and (cpu, memory, pids) == ("true", "true", "true"),
                        "effective cgroup enforcement unavailable in selected hosted lane")

        checked("approved image pull", "pull", "--platform=linux/amd64", _KI_IMAGE, timeout=100)
        inspected = checked("image metadata", "image", "inspect", "--format",
                            "{{.Os}}/{{.Architecture}} {{.Id}} {{json .RepoDigests}}", _KI_IMAGE)
        image_platform, image_id, digests = inspected.split(" ", 2)
        self.assertEqual(image_platform, "linux/amd64")
        self.assertRegex(image_id, r"^sha256:[0-9a-f]{64}$")
        digest = _KI_IMAGE.split("@", 1)[1]
        self.assertTrue(any(f"{repo}@{digest}" in json.loads(digests) for repo in
                            ("python", "library/python", "docker.io/library/python")))
        evidence["image_id"] = image_id

        name = "devobs-ki-" + uuid4().hex
        label = f"devobs.ki.canary={name}"
        cid = name
        try:
            created = checked(
                "create", "container", "create", "--name", name, "--label", label,
                "--pull=never", "--platform=linux/amd64", "--user=65532:65532", "--read-only",
                "--network=none", "--ipc=none", "--cgroupns=private", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=128m",
                "--memory-swap=128m", "--cpus=0.5", "--workdir=/ki/output", "--log-driver=none",
                "--mount", f"type=bind,src={inputs},dst=/ki/inputs,readonly,bind-recursive=disabled,bind-propagation=rprivate",
                "--mount", f"type=bind,src={output},dst=/ki/output,bind-recursive=disabled,bind-propagation=rprivate",
                "--entrypoint=/usr/bin/env", _KI_IMAGE, "-i", "PATH=/usr/local/bin:/usr/bin:/bin",
                "LC_ALL=C", "/usr/local/bin/python3", "-I", "-B", "/ki/inputs/canary.py",
                str(ROOT), str(sentinel),
            )
            self.assertRegex(created, r"^[0-9a-f]{64}$")
            cid = created
            launch = checked("mounts and isolation settings", "container", "inspect", "--format",
                             "{{.Image}} {{.Config.User}} {{.HostConfig.ReadonlyRootfs}} "
                             "{{.HostConfig.NetworkMode}} {{.HostConfig.Privileged}} "
                             "{{.HostConfig.CgroupnsMode}} {{json .Mounts}}", cid)
            image, user, readonly, network, privileged, cgroup_mode, mounts = launch.split(" ", 6)
            self.assertEqual((image, user, readonly, network, privileged, cgroup_mode),
                             (image_id, "65532:65532", "true", "none", "false", "private"))
            mounts = json.loads(mounts)
            self.assertEqual(len(mounts), 2)
            self.assertEqual({(item["Type"], item["Source"], item["Destination"], item["RW"], item["Propagation"])
                              for item in mounts}, {
                ("bind", str(inputs), "/ki/inputs", False, "rprivate"),
                ("bind", str(output), "/ki/output", True, "rprivate"),
            })
            run = docker("container", "start", "--attach", cid, timeout=25)
            try:
                report = json.loads(run.stdout)
                controls, effective = report["controls"], report["effective_limits"]
            except (ValueError, TypeError, KeyError):
                self.fail("canary did not emit a valid sanitized report")
            self.assertEqual(set(controls), _KI_CONTROLS)
            self.assertLessEqual(set(controls.values()), {"PASS", "FAIL"})
            self.assertLessEqual(set(effective), set(_KI_LIMITS))
            self.assertTrue(all(isinstance(value, str) and re.fullmatch(
                r"(?:[0-9]{1,20}|max)(?: [0-9]{1,20})?", value
            ) for value in effective.values()))
            evidence["controls"] = controls
            evidence["effective_limits"] = effective
            expected_exit = 0 if set(controls.values()) == {"PASS"} else 1
            state = checked("termination", "container", "inspect", "--format",
                            "{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}", cid)
            self.assertEqual((run.returncode, state), (expected_exit, f"exited {expected_exit} false"))
            self.assertEqual((output / "marker.txt").read_text(), "synthetic output\n")
            self.assertEqual(fixture.read_text(), "independent synthetic input\n")
        finally:
            owned = docker("container", "inspect", "--format", '{{index .Config.Labels "devobs.ki.canary"}}', cid)
            if owned.returncode == 0 and owned.stdout.strip() == name:
                checked("scoped cleanup", "container", "rm", "--force", cid)
            remaining = checked("cleanup verification", "container", "ls", "--all",
                                "--filter", f"label={label}", "--format", "{{.ID}}")
            self.assertFalse(remaining, "owned canary container remains")
            evidence["cleanup"] = "PASS"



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
        hosted = contract.get("hosted_runtime_isolation_evidence")
        if hosted is not None:
            self.assertEqual(hosted["scope"], "recorded_hosted_synthetic_run")
            self.assertEqual(contract["runtime_isolation_scope"], hosted["scope"])
            self.assertEqual(hosted["image"]["reference"], _KI_IMAGE)
            self.assertEqual(hosted["runner"]["platform"], "linux/amd64")
            for key in ("pr_head_sha", "tested_merge_sha"):
                self.assertRegex(hosted[key], r"^[0-9a-f]{40}$")
            self.assertRegex(hosted["configuration_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(hosted["canary_sha256"], hashlib.sha256(_KI_CANARY.encode()).hexdigest())
            for key in ("run_id", "run_attempt", "job_id"):
                self.assertIs(type(hosted[key]), int)
                self.assertGreater(hosted[key], 0)
            hosted_results = hosted["controls"]
            self.assertEqual(set(hosted_results), _KI_CONTROLS)
            self.assertLessEqual(set(hosted_results.values()), {"PASS", "FAIL", "NOT_RUN"})
            self.assertIn(hosted["cleanup"], {"PASS", "FAIL", "NOT_RUN"})
            self.assertEqual(hosted["requested_limits"], _KI_LIMITS)
            hosted_pass = (
                set(hosted_results.values()) == {"PASS"} and hosted["cleanup"] == "PASS"
                and hosted["effective_limits"] == _KI_LIMITS
                and hosted["daemon"]["cgroup"] == "2"
                and hosted["daemon"]["supports_limits"] == ["true"] * 3
            )
            expected_status = "VERIFIED_RUNTIME_ISOLATION" if hosted_pass else "RUNTIME_ISOLATION_UNVERIFIED"
            self.assertEqual(hosted["status"], expected_status)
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
