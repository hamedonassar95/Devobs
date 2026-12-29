import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

from scripts.assess_change import is_ai_intelligence_console, is_node, is_python_dependency


ROOT = Path(__file__).resolve().parents[1]


class PythonDependencyAutomationTests(unittest.TestCase):
    def test_reusable_python_compile_preflight_rejects_missing_paths(self):
        workflow = (ROOT / ".github/workflows/reusable-python-ci.yml").read_text(encoding="utf-8")
        preflight = workflow.split("- name: Validate workflow inputs\n", 1)[1]
        script = textwrap.dedent(preflight.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "existing.py").write_text("value = 1\n", encoding="utf-8")
            (root / "module").mkdir()
            for paths, expected_error in (
                ([], None),
                (["existing.py", "module"], None),
                (["existing.py", "missing.py"], "Compile path must exist"),
                (["../outside.py"], "Workflow paths must stay inside"),
            ):
                with self.subTest(paths=paths):
                    result = subprocess.run(
                        [sys.executable, "-c", script], cwd=root,
                        env={**os.environ, "TEST_RUNNER": "none", "REQUIREMENTS_FILE": "",
                             "COMPILE_PATHS_JSON": json.dumps(paths), "TEST_PATH": "tests"},
                        capture_output=True, check=False, text=True, timeout=5,
                    )
                    if expected_error is None:
                        self.assertEqual(result.returncode, 0, result.stderr)
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(expected_error, result.stderr)

    def test_bandit_is_declared_and_used_by_ci(self):
        requirements = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

        self.assertRegex(requirements, r"(?m)^bandit==[0-9][^\s]*$")
        self.assertRegex(requirements, r"(?m)^pip==[0-9][^\s]*$")
        self.assertIn("cache-dependency-path: requirements-dev.lock", workflow)
        self.assertIn(
            "python3 -m pip install --disable-pip-version-check --require-hashes -r requirements-dev.lock",
            workflow,
        )
        self.assertIn("python3 -m bandit -r scripts tools devobs -x scripts/check_site.py", workflow)
        self.assertIn("pip-audit --requirement requirements-dev.lock", workflow)
        self.assertIn("pip-audit --requirement requirements-api.lock", workflow)

    def assert_psycopg_pair(self, source, lock):
        pin = re.search(r"^psycopg\[binary\]==(\S+)$", source, re.MULTILINE)
        self.assertIsNotNone(pin, "Expected an exact psycopg[binary] pin")
        for package in ("psycopg", "psycopg-binary"):
            versions = re.findall(rf"^{package}==(\S+)", lock, re.MULTILINE)
            self.assertEqual(versions, [pin.group(1)], package)

    def test_api_lock_matches_psycopg_binary_extra(self):
        self.assert_psycopg_pair(
            (ROOT / "requirements-api.txt").read_text(encoding="utf-8"),
            (ROOT / "requirements-api.lock").read_text(encoding="utf-8"),
        )

    def test_psycopg_pair_rejects_missing_or_stale_binary(self):
        source = "psycopg[binary]==3.3.11"
        driver = "psycopg==3.3.11\n"
        self.assert_psycopg_pair(source, driver + "psycopg-binary==3.3.11")
        for binary in ("", "psycopg-binary==3.3.10"):
            with self.subTest(binary=binary), self.assertRaisesRegex(AssertionError, "psycopg-binary"):
                self.assert_psycopg_pair(source, driver + binary)

    def test_api_and_security_locks_cover_direct_dependencies_with_hashes(self):
        for source_name, lock_name in (
            ("requirements-api.txt", "requirements-api.lock"),
            ("requirements-dev.txt", "requirements-dev.lock"),
        ):
            with self.subTest(lock=lock_name):
                source = (ROOT / source_name).read_text(encoding="utf-8")
                lock = (ROOT / lock_name).read_text(encoding="utf-8")
                lock_entries = {
                    line.strip().rstrip("\\").strip().lower()
                    for line in lock.splitlines()
                    if line and not line.startswith(("#", " ", "\t"))
                }
                for line in source.splitlines():
                    match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^]]+\])?==([^\s]+)$", line)
                    if match:
                        package = match.group(1).lower().replace("_", "-")
                        version = match.group(2)
                        self.assertIn(f"{package}=={version}", lock_entries)

                requirement_start = re.compile(r"^[A-Za-z0-9_.-]+==")
                lines = lock.splitlines()
                found = 0
                for index, line in enumerate(lines):
                    if not requirement_start.match(line):
                        continue
                    found += 1
                    stanza = []
                    for candidate in lines[index + 1:]:
                        if not candidate.strip() or requirement_start.match(candidate) or candidate.startswith("#"):
                            break
                        stanza.append(candidate)
                    self.assertRegex("\n".join(stanza), r"--hash=sha256:[0-9a-f]{64}")
                self.assertGreater(found, 0)

    def test_python_ci_consumes_hash_locked_files_and_dependency_changes_select_it(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        reusable = (ROOT / ".github/workflows/reusable-python-ci.yml").read_text(encoding="utf-8")
        self.assertIn("requirements_file: requirements-api.lock", ci)
        self.assertIn("requirements-api.lock", ci)
        self.assertIn("--require-hashes", reusable)
        for name in (
            "requirements-api.txt", "requirements-dev.txt",
            "requirements-api.lock", "requirements-dev.lock",
        ):
            with self.subTest(path=name):
                self.assertTrue(is_python_dependency(PurePosixPath(name)))

    def test_dependabot_updates_python_dependencies_weekly(self):
        config = (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")

        self.assertRegex(
            config,
            re.compile(
                r'(?ms)^  - package-ecosystem: "pip"\s+'
                r'directory: "/"\s+'
                r'target-branch: "main"\s+'
                r'schedule:\s+interval: "weekly"(?:\s|$)'
            ),
        )

        self.assertRegex(
            config,
            re.compile(
                r'(?ms)^  - package-ecosystem: "npm"\s+'
                r'directory: "/apps/ai-intelligence-console"\s+'
                r'schedule:\s+interval: "weekly"(?:\s|$)'
            ),
        )

    def test_dependency_manifest_changes_select_python_ci(self):
        self.assertTrue(is_python_dependency(PurePosixPath("requirements-dev.txt")))

    def test_ai_intelligence_console_changes_select_node_ci(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        for name in (
            "apps/ai-intelligence-console/src/App.tsx",
            "apps/ai-intelligence-console/src/services/firebaseApp.ts",
            "apps/ai-intelligence-console/package-lock.json",
            "apps/ai-intelligence-console/README.md",
        ):
            with self.subTest(path=name):
                path = PurePosixPath(name)
                self.assertTrue(is_ai_intelligence_console(path))
                self.assertTrue(is_node(path))

        self.assertIn("console_required: ${{ steps.assess.outputs.console_required }}", workflow)
        self.assertIn("npm ci", workflow)
        self.assertIn("npm audit --audit-level=high", workflow)
        self.assertIn("npm run lint", workflow)
        self.assertIn("npm run build", workflow)


if __name__ == "__main__":
    unittest.main()
