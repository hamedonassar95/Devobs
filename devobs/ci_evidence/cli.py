"""Read only explicit local JSON files and emit bounded, deterministic reports."""

import argparse
import os
from pathlib import Path
import stat
import sys

from devobs.integration_control.security import MAX_DOCUMENT_BYTES, canonical_json, strict_json_loads

from .adapters import normalize
from .models import EvidenceError, MAX_INPUTS, object_fields, require, version
from .report import combine, render_markdown, summarize


MAX_INTERCHANGE_BYTES = 16 * 1024 * 1024


def _read(path, budget, *, interchange=False):
    candidate = Path(path)
    if not stat.S_ISREG(candidate.lstat().st_mode):
        raise OSError("not a regular input file")
    # Do not follow replaced symlinks or block on special files on platforms supporting these flags.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(candidate, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("not a regular input file")
        limit = budget if interchange else min(budget, MAX_DOCUMENT_BYTES)
        data = stream.read(limit + 1)
    require(len(data) <= limit, "input_too_large")
    try:
        document = strict_json_loads(data.decode("utf-8"))
    except (RecursionError, ValueError) as exc:
        raise EvidenceError("invalid_json") from exc
    if not isinstance(document, dict) or "source_kind" in document:
        require(len(data) <= MAX_DOCUMENT_BYTES, "input_too_large")
    return document, len(data)


def _batch(document):
    if isinstance(document, dict) and "source_kind" in document:
        object_fields(document, {"schema_version", "source_kind", "provenance", "payload"}, code="invalid_envelope")
        version(document["schema_version"])
        return normalize(document["source_kind"], document["payload"], provenance=document["provenance"])
    return document


def main(argv=None, *, stdout=None, stderr=None):
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "normalize", "summarize", "report"))
    parser.add_argument("inputs", nargs="+", metavar="JSON")
    parser.add_argument("--policy", metavar="JSON")
    parser.add_argument("--output", metavar="FILE")
    args = parser.parse_args(argv)
    try:
        require(len(args.inputs) <= MAX_INPUTS, "too_many_input_files")
        require(not args.policy or args.command in ("summarize", "report"), "policy_not_applicable")
        batches = []
        budget = MAX_INTERCHANGE_BYTES
        for index, path in enumerate(args.inputs):
            try:
                document, size = _read(path, budget, interchange=True)
                budget -= size
                batches.append(_batch(document))
            except EvidenceError as exc:
                raise EvidenceError(f"inputs[{index}]: {exc}") from exc
        policy = None
        if args.policy:
            policy, _ = _read(args.policy, budget)
            require(policy is not None, "invalid_policy")
        if args.command in ("validate", "normalize"):
            batch = combine(batches)
            result = {"schema_version": 1, "valid": True, "evidence_record_count": len(batch["records"]),
                      "diagnostics": batch["diagnostics"]} if args.command == "validate" else batch
        else:
            result = summarize(batches, policy)
        output = render_markdown(result) if args.command == "report" else canonical_json(result) + "\n"
    except EvidenceError as exc:
        print(canonical_json({"error": "INVALID", "diagnostic": str(exc)}), file=stderr)
        return 2
    except OSError:
        print("UNREADABLE: a required local input could not be read", file=stderr)
        return 3
    try:
        if args.output is None:
            stdout.write(output)
            stdout.flush()
        else:
            with Path(args.output).open("xb") as stream:
                stream.write(output.encode("utf-8"))
    except OSError:
        print("UNWRITABLE: output could not be written or already exists", file=stderr)
        return 4
    return 0
