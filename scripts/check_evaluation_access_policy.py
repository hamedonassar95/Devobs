"""Check explicit development file paths without reading the target files."""

from __future__ import annotations

import argparse
import json
import re
import stat
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = "knowledge/evaluation/access_policy.json"
FIELDS = {"schema_version", "sealed_v2_status", "allowed_files", "restricted_files"}
SCOPED_FIELDS = FIELDS | {"grants"}
GRANT_FIELDS = {"repository", "revision", "project", "path", "operation"}
EXECUTION_FIELDS = {"cwd", "runtime_digest", "dependency_digests", "argv", "inputs", "outputs"}
OPERATIONS = ("READ", "CREATE", "MODIFY", "EXECUTE")
COMPONENT = re.compile(r"[A-Za-z0-9_.-]+")
WINDOWS_DEVICE = re.compile(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", re.IGNORECASE)
REVISION = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


class PolicyError(ValueError):
    """A content-free policy or access denial."""


@dataclass(frozen=True)
class ApprovalContext:
    """Coordinates supplied by the trusted authorization caller."""

    repository: str
    revision: str
    project: str


@dataclass(frozen=True)
class _Execution:
    cwd: str
    runtime_digest: str
    dependency_digests: tuple[str, ...]
    argv: tuple[str, ...]
    inputs: tuple[str, ...]
    outputs: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class _Grant:
    context: ApprovalContext
    path: str
    operation: str
    execution: _Execution | None


@dataclass(frozen=True)
class _Policy:
    allowed: frozenset[str]
    restricted: frozenset[str]
    grants: frozenset[_Grant]


def canonical_parts(value: object) -> list[str]:
    if not isinstance(value, str):
        raise PolicyError("invalid path specification")
    parts = value.split("/")
    for part in parts:
        if (
            not COMPONENT.fullmatch(part)
            or part.endswith(".")
            or WINDOWS_DEVICE.fullmatch(part.split(".")[0])
        ):
            raise PolicyError("invalid path specification")
    return parts


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise PolicyError("duplicate policy field")
        result[key] = value
    return result


def _load_policy(path: Path) -> _Policy:
    policy = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    version = policy.get("schema_version") if isinstance(policy, dict) else None
    if (
        type(version) is not int
        or version not in (1, 2)
        or policy.keys() != (FIELDS if version == 1 else SCOPED_FIELDS)
        or policy["sealed_v2_status"] != "EXPOSED_NOT_INDEPENDENT"
    ):
        raise PolicyError("invalid policy header")
    seen = set()
    for key in ("allowed_files", "restricted_files"):
        entries = policy[key]
        if not isinstance(entries, list) or not entries:
            raise PolicyError("invalid policy file list")
        for entry in entries:
            parts = canonical_parts(entry)
            folded = entry.lower()
            if parts[0].lower() == ".git" or folded in seen:
                raise PolicyError("forbidden or overlapping policy entry")
            seen.add(folded)
    for entry in seen:
        if any("/".join(entry.split("/")[:i]) in seen for i in range(1, entry.count("/") + 1)):
            raise PolicyError("policy file used as a directory")
    restricted = frozenset(policy["restricted_files"])
    return _Policy(frozenset(policy["allowed_files"]), restricted,
                   _load_grants(policy.get("grants", []), restricted))


def load_policy(path: Path) -> tuple[frozenset[str], frozenset[str]]:
    """Return the legacy read allowlist and restrictions for either version."""
    policy = _load_policy(path)
    return policy.allowed, policy.restricted


def _check_context(context: ApprovalContext) -> None:
    if (
        type(context) is not ApprovalContext
        or context.repository != "hamedonassar95/Devobs"
        or context.project != "DEVOBS"
        or not isinstance(context.revision, str)
        or not REVISION.fullmatch(context.revision)
        or context.revision == "0" * 40
    ):
        raise PolicyError("invalid approval context")


def _scoped_parts(value: str, restricted: frozenset[str]) -> list[str]:
    parts = canonical_parts(value)
    folded = value.lower()
    for path in restricted:
        denied = path.lower()
        if folded == denied or folded.startswith(denied + "/") or denied.startswith(folded + "/"):
            raise PolicyError("restricted file")
    if any(part.lower() in {".git", ".env", ".ssh", ".gnupg"}
           or part.lower().startswith(".env.") for part in parts):
        raise PolicyError("protected path")
    return parts


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item or "\x00" in item for item in value
    ):
        raise PolicyError("invalid execution bundle")
    return tuple(value)


def _execution(value: object, path: str, restricted: frozenset[str]) -> _Execution:
    if not isinstance(value, dict) or value.keys() != EXECUTION_FIELDS:
        raise PolicyError("invalid execution bundle")
    cwd = value["cwd"]
    if cwd != ".":
        _scoped_parts(cwd, restricted)
    runtime = value["runtime_digest"]
    dependencies = _strings(value["dependency_digests"])
    argv = _strings(value["argv"])
    inputs = _strings(value["inputs"])
    if (not isinstance(runtime, str) or not DIGEST.fullmatch(runtime)
            or any(not DIGEST.fullmatch(item) for item in dependencies)
            or len(set(dependencies)) != len(dependencies) or not argv or path not in inputs):
        raise PolicyError("invalid execution bundle")
    for item in inputs:
        _scoped_parts(item, restricted)
    outputs = []
    if not isinstance(value["outputs"], list):
        raise PolicyError("invalid execution bundle")
    for output in value["outputs"]:
        if (not isinstance(output, dict) or output.keys() != {"path", "operation"}
                or output["operation"] not in ("CREATE", "MODIFY")):
            raise PolicyError("invalid execution output")
        _scoped_parts(output["path"], restricted)
        outputs.append((output["path"], output["operation"]))
    input_paths = {item.lower(): item for item in inputs}
    output_paths = {item.lower(): item for item, _ in outputs}
    if len(input_paths) != len(inputs) or len(output_paths) != len(outputs):
        raise PolicyError("overlapping execution paths")
    for item, operation in outputs:
        if item.lower() in input_paths and (input_paths[item.lower()] != item or operation != "MODIFY"):
            raise PolicyError("overlapping execution paths")
    return _Execution(cwd, runtime, dependencies, argv, inputs, tuple(outputs))


def _load_grants(entries: object, restricted: frozenset[str]) -> frozenset[_Grant]:
    if not isinstance(entries, list):
        raise PolicyError("invalid grant list")
    grants = set()
    spellings = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("operation") not in OPERATIONS:
            raise PolicyError("invalid scoped grant")
        operation = entry["operation"]
        fields = GRANT_FIELDS | {"execution"} if operation == "EXECUTE" else GRANT_FIELDS
        if entry.keys() != fields:
            raise PolicyError("invalid scoped grant")
        context = ApprovalContext(entry["repository"], entry["revision"], entry["project"])
        _check_context(context)
        path = entry["path"]
        _scoped_parts(path, restricted)
        if operation in ("CREATE", "MODIFY") and path.lower() == POLICY_PATH.lower():
            raise PolicyError("protected policy path")
        if spellings.setdefault((context, path.lower()), path) != path:
            raise PolicyError("ambiguous scoped grant path")
        execution = _execution(entry["execution"], path, restricted) if operation == "EXECUTE" else None
        grant = _Grant(context, path, operation, execution)
        if grant in grants:
            raise PolicyError("duplicate scoped grant")
        grants.add(grant)
    for context, folded in spellings:
        parts = folded.split("/")
        if any((context, "/".join(parts[:index])) in spellings for index in range(1, len(parts))):
            raise PolicyError("scoped grant file used as a directory")
    return frozenset(grants)


def _unlinked_metadata(path: Path) -> stat.struct_stat:
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_reparse_tag", 0):
        raise PolicyError("linked path")
    return metadata


def _directory(root: Path, parts: list[str]) -> Path:
    current = root
    if not stat.S_ISDIR(_unlinked_metadata(current).st_mode):
        raise PolicyError("invalid parent directory")
    for part in parts:
        current = current / part
        if not stat.S_ISDIR(_unlinked_metadata(current).st_mode):
            raise PolicyError("invalid parent directory")
    return current


def _workspace_root(root: Path) -> Path:
    # Preserve the supplied components so the metadata walk can inspect links.
    absolute = root.absolute()
    if not absolute.is_absolute() or ".." in absolute.parts:
        raise PolicyError("invalid workspace root")
    return _directory(Path(absolute.anchor), list(absolute.parts[1:]))


def regular_file(root: Path, parts: list[str]) -> Path:
    current = root
    for index, part in enumerate(parts):
        current = current / part
        metadata = _unlinked_metadata(current)
        if index < len(parts) - 1:
            if not stat.S_ISDIR(metadata.st_mode):
                raise PolicyError("invalid parent directory")
        elif not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise PolicyError("expected an unlinked regular file")
    return current


def check_access(
    root: Path, value: str, allowed: frozenset[str], restricted: frozenset[str]
) -> None:
    parts = canonical_parts(value)
    if value in restricted:
        raise PolicyError("restricted file")
    if value not in allowed:
        raise PolicyError("file is outside the allowlist")
    regular_file(root, parts)


def _check_grant(root: Path, policy: _Policy, grant: _Grant) -> None:
    parts = _scoped_parts(grant.path, policy.restricted)
    if grant not in policy.grants:
        raise PolicyError("no matching scoped grant")
    if grant.operation == "CREATE":
        parent = _directory(root, parts[:-1])
        try:
            (parent / parts[-1]).lstat()
        except FileNotFoundError:
            return
        raise PolicyError("creation target already exists")
    regular_file(root, parts)


def check_scoped_access(
    root: Path, value: str, operation: str, *, context: ApprovalContext,
    execution: dict | None = None,
) -> None:
    """Validate an operation against the trusted policy, using metadata only."""
    try:
        root = _workspace_root(root)
        policy = _load_policy(regular_file(root, canonical_parts(POLICY_PATH)))
    except (OSError, ValueError, RecursionError) as error:
        raise PolicyError("invalid or unreadable policy") from error
    _scoped_parts(value, policy.restricted)
    _check_context(context)
    if operation not in OPERATIONS or (operation != "EXECUTE" and execution is not None):
        raise PolicyError("invalid operation")
    bundle = _execution(execution, value, policy.restricted) if operation == "EXECUTE" else None
    try:
        _check_grant(root, policy, _Grant(context, value, operation, bundle))
        if bundle is not None:
            _directory(root, [] if bundle.cwd == "." else canonical_parts(bundle.cwd))
            for path in bundle.inputs:
                _check_grant(root, policy, _Grant(context, path, "READ", None))
            for path, output_operation in bundle.outputs:
                _check_grant(root, policy, _Grant(context, path, output_operation, None))
    except OSError as error:
        raise PolicyError("path metadata unavailable") from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("paths", nargs="+", metavar="PATH")
    args = parser.parse_args()
    try:
        allowed, restricted = load_policy(regular_file(ROOT, canonical_parts(POLICY_PATH)))
    except (OSError, ValueError, RecursionError):
        print("DENIED: invalid or unreadable policy")
        return 1
    for index, path in enumerate(args.paths, start=1):
        try:
            check_access(ROOT, path, allowed, restricted)
        except PolicyError as error:
            print(f"DENIED: argument {index}: {error}")
            return 1
        except OSError:
            print(f"DENIED: argument {index}: path metadata unavailable")
            return 1
    print(f"ALLOWED: {len(args.paths)} explicit file path(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
