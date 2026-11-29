"""Check explicit development file paths without reading the target files."""

from __future__ import annotations

import argparse
import json
import re
import stat
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = "knowledge/evaluation/access_policy.json"
FIELDS = {"schema_version", "sealed_v2_status", "allowed_files", "restricted_files"}
COMPONENT = re.compile(r"[A-Za-z0-9_.-]+")
WINDOWS_DEVICE = re.compile(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", re.IGNORECASE)


class PolicyError(ValueError):
    """A content-free policy or access denial."""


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


def load_policy(path: Path) -> tuple[frozenset[str], frozenset[str]]:
    policy = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if (
        not isinstance(policy, dict)
        or policy.keys() != FIELDS
        or type(policy["schema_version"]) is not int
        or policy["schema_version"] != 1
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
    return frozenset(policy["allowed_files"]), frozenset(policy["restricted_files"])


def regular_file(root: Path, parts: list[str]) -> Path:
    current = root
    for index, part in enumerate(parts):
        current = current / part
        metadata = current.lstat()
        if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_reparse_tag", 0):
            raise PolicyError("linked path")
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
