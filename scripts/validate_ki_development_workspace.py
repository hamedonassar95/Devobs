"""Validate a KI development workspace built from independently authored fixtures."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

CHECKOUT = Path(__file__).resolve().parents[1]
MANIFEST = "manifest.json"
FORMAT_VERSION = 1
ACCESS_POLICY_VERSION = 1
SCOPE = "synthetic_fixture"
HANDOFF_SCOPE = "real_development_artifact_handoff"
HANDOFF_VERSION = 1
PENDING = "DATA_EXPORT_PENDING_HUMAN_APPROVAL"
RECORD_COUNTS = {"development-queries.jsonl": 80, "development-chunks.jsonl": 120}
MAX_ARTIFACT_BYTES = 4 * 1024 * 1024
FROZEN_DIGESTS = frozenset({
    "ec91ac9b91a5308cc9cf2a2afb1530de4f42d4e990ad316a5f743eaf7c6e6c50",
    "783f381664106f14dd4a062ac6f1e57ead08c72a553c2c650e9e03f264e1ec02",
    "5774d5b8a059c0dc01e0f84f89cb43be537ea0141dd9778f5de21768dc292b9a",
    "e19b46528b24751dcf540ec63e14dd9071dd8884dd8287c2f713c95001baffe8",
    "a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6",
    "979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38",
    "998ed2efeaa64eae1f0ca5fe7abbd79fda46a8ee909f885243e44d0f89158b53",
})


class WorkspaceError(ValueError):
    """A content-free workspace rejection."""


def external_path(raw):
    if sys.platform != "linux":
        raise WorkspaceError("workspace tools require Linux")
    parts = raw.removeprefix("/").split("/")
    if any(part in {"", ".", ".."} for part in parts) or any(c in raw for c in "\\:\x00"):
        raise WorkspaceError("ambiguous path or traversal")
    path = Path(os.path.abspath(raw))
    if path.is_relative_to(CHECKOUT) or CHECKOUT.is_relative_to(path):
        raise WorkspaceError("workspace paths must be outside the checkout")
    return path


@contextmanager
def directory(path):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    checkout = CHECKOUT.stat()
    descriptor = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            if os.path.samestat(os.fstat(descriptor), checkout):
                raise WorkspaceError("checkout directory alias")
        yield descriptor
    finally:
        os.close(descriptor)


def inventory(descriptor, *, complete):
    names = set(RECORD_COUNTS)
    if complete:
        names.add(MANIFEST)
    if set(os.listdir(descriptor)) != names:
        raise WorkspaceError("missing or unexpected workspace files")


def require_regular(metadata):
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise WorkspaceError("expected an unlinked regular file")


def file_version(metadata):
    return (metadata.st_dev, metadata.st_ino, metadata.st_mode, metadata.st_nlink,
            metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns)


def read_file(descriptor, name, limit):
    before = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
    require_regular(before)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=descriptor), "rb") as stream:
        if file_version(os.fstat(stream.fileno())) != file_version(before):
            raise WorkspaceError("workspace file changed")
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    current = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
    if file_version(before) != file_version(after) or file_version(after) != file_version(current):
        raise WorkspaceError("workspace file changed")
    if len(data) > limit:
        raise WorkspaceError("workspace file exceeds the size limit")
    return data


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise WorkspaceError("duplicate record field")
        result[key] = value
    return result


def check_records(data, expected):
    lines = data.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    if len(lines) != expected:
        raise WorkspaceError("incorrect record count")
    seen = set()
    for line in lines:
        try:
            record = json.loads(line.decode("utf-8"), object_pairs_hook=unique_object)
        except (ValueError, RecursionError):
            raise WorkspaceError("invalid synthetic JSONL record") from None
        if not isinstance(record, dict) or record.keys() != {"id", "split", "text"}:
            raise WorkspaceError("invalid synthetic record fields")
        if record["split"] != "development":
            raise WorkspaceError("non-development partition")
        if any(not isinstance(value, str) or not value.strip() for value in record.values()):
            raise WorkspaceError("invalid synthetic record values")
        if record["id"] in seen:
            raise WorkspaceError("duplicate record ID")
        seen.add(record["id"])


def load_artifacts(descriptor, pins):
    payloads = {}
    for name in RECORD_COUNTS:
        data = read_file(descriptor, name, MAX_ARTIFACT_BYTES)
        digest = hashlib.sha256(data).hexdigest()
        if digest in FROZEN_DIGESTS or digest != pins[name]:
            raise WorkspaceError("artifact fingerprint is restricted or does not match its pin")
        payloads[name] = data
    for name, data in payloads.items():
        check_records(data, RECORD_COUNTS[name])
    return payloads


def manifest_bytes(source_commit, pins):
    manifest = {
        "source_commit": source_commit,
        "format_version": FORMAT_VERSION,
        "access_policy_version": ACCESS_POLICY_VERSION,
        "scope": SCOPE,
        "artifact_count": len(RECORD_COUNTS),
        "record_count": sum(RECORD_COUNTS.values()),
        "artifacts": {
            name: {"sha256": pins[name], "record_count": count}
            for name, count in RECORD_COUNTS.items()
        },
    }
    return (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")


def validate_workspace(workspace, source_commit, pins):
    check_contract(source_commit, pins)
    expected = manifest_bytes(source_commit, pins)
    with directory(external_path(workspace)) as descriptor:
        inventory(descriptor, complete=True)
        if read_file(descriptor, MANIFEST, len(expected)) != expected:
            raise WorkspaceError("manifest does not match the canonical approved contract")
        load_artifacts(descriptor, pins)
        inventory(descriptor, complete=True)


def add_contract_arguments(parser):
    parser.add_argument("--synthetic", action="store_true", help="use independent synthetic fixtures")
    parser.add_argument("--source-commit", help="expected source commit SHA")
    parser.add_argument("--queries-sha256", help="approved query fixture SHA-256")
    parser.add_argument("--chunks-sha256", help="approved chunk fixture SHA-256")


def check_contract(source_commit, pins):
    if not isinstance(source_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise WorkspaceError("expected a full lowercase source commit SHA")
    if pins.keys() != RECORD_COUNTS.keys():
        raise WorkspaceError("expected pins for exactly the approved artifact paths")
    for digest in pins.values():
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise WorkspaceError("expected lowercase SHA-256 artifact pins")
        if digest in FROZEN_DIGESTS:
            raise WorkspaceError("frozen artifact pins are denied")


def check_real_artifact_handoff(handoff, *, reviewed_sha256, reviewed_approval_reference):
    """Check in-memory handoff metadata against independently reviewed owner evidence."""
    if (
        not isinstance(reviewed_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", reviewed_sha256)
        or not isinstance(reviewed_approval_reference, str)
        or not re.fullmatch(r"[!-~]{1,256}", reviewed_approval_reference)
    ):
        raise WorkspaceError(PENDING)
    if (
        not isinstance(handoff, dict)
        or handoff.keys() != {
            "handoff_version", "scope", "partition", "source_version", "source_commit",
            "custodian_id", "provenance_reference", "owner_approval_reference", "artifacts",
        }
        or type(handoff["handoff_version"]) is not int
        or handoff["handoff_version"] != HANDOFF_VERSION
        or handoff["scope"] != HANDOFF_SCOPE
        or handoff["partition"] != "development"
    ):
        raise WorkspaceError("invalid real development handoff")
    for key in ("source_version", "custodian_id", "provenance_reference", "owner_approval_reference"):
        if not isinstance(handoff[key], str) or not re.fullmatch(r"[!-~]{1,256}", handoff[key]):
            raise WorkspaceError("invalid handoff reference")

    artifacts = handoff["artifacts"]
    if not isinstance(artifacts, dict) or artifacts.keys() != RECORD_COUNTS.keys():
        raise WorkspaceError("invalid handoff artifact inventory")
    pins = {}
    for name, expected_count in RECORD_COUNTS.items():
        artifact = artifacts[name]
        if (
            not isinstance(artifact, dict)
            or artifact.keys() != {"sha256", "record_count"}
            or type(artifact["record_count"]) is not int
            or artifact["record_count"] != expected_count
        ):
            raise WorkspaceError("invalid handoff artifact metadata")
        pins[name] = artifact["sha256"]
    check_contract(handoff["source_commit"], pins)
    if len(set(pins.values())) != len(pins):
        raise WorkspaceError("handoff requires distinct artifact digests")

    canonical = json.dumps(handoff, sort_keys=True, separators=(",", ":")).encode("ascii")
    if (
        handoff["owner_approval_reference"] != reviewed_approval_reference
        or hashlib.sha256(canonical).hexdigest() != reviewed_sha256
    ):
        raise WorkspaceError(PENDING)


def expected_contract(args):
    if not args.synthetic:
        raise WorkspaceError(PENDING)
    return args.source_commit, {
        "development-queries.jsonl": args.queries_sha256,
        "development-chunks.jsonl": args.chunks_sha256,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("workspace")
    add_contract_arguments(parser)
    args = parser.parse_args()
    try:
        source_commit, pins = expected_contract(args)
        validate_workspace(args.workspace, source_commit, pins)
    except WorkspaceError as exc:
        print(f"DENIED: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("DENIED: workspace filesystem check failed", file=sys.stderr)
        return 1
    print("VALID: synthetic development workspace")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
