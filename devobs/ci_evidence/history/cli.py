"""Local-only CLI for history stores and reports."""

import argparse

from devobs.integration_control.security import MAX_DOCUMENT_BYTES, canonical_json

from ..cli import MAX_INTERCHANGE_BYTES, _batch, _read, _write_output
from ..models import EvidenceError, MAX_INPUTS, require
from .analysis import compare, trends
from .query import ROW_FILTERS, SCOPE_FILTERS
from .reporting import render_markdown
from .storage import DEFAULT_MAX_BYTES, HistoryStore, StorageError

EXIT_STORAGE = {"UNAVAILABLE": 6, "UNSUPPORTED_SCHEMA": 8, "LIMIT_REACHED": 9}


def _parser():
    parser = argparse.ArgumentParser(prog="python -m devobs.ci_evidence history", description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for name in ("init", "ingest", "list", "show", "compare", "trends"):
        action = commands.add_parser(name)
        action.add_argument("--store", required=True, metavar="DB")
        action.add_argument("--output", metavar="NEW_FILE")
        if name == "init":
            action.add_argument("--max-bytes", default=DEFAULT_MAX_BYTES, type=int)
        if name == "ingest":
            action.add_argument("inputs", nargs="+", metavar="JSON")
            action.add_argument("--policy", metavar="JSON")
            action.add_argument("--workflow", metavar="NAME")
        if name == "list":
            for key in (*SCOPE_FILTERS, *ROW_FILTERS, "after", "before"):
                action.add_argument("--" + key, type=int if key in ("run", "attempt") else str)
            action.add_argument("--limit", type=int, default=50)
        if name in ("compare", "trends"):
            action.add_argument("--format", choices=("json", "markdown"), default="json")
        if name == "compare":
            action.add_argument("snapshots", nargs=2, metavar="SNAPSHOT")
        if name in ("trends", "show"):
            action.add_argument("snapshots", nargs="+" if name == "trends" else 1, metavar="SNAPSHOT")
    return parser


def _ingest(args, store):
    require(len(args.inputs) <= MAX_INPUTS, "too_many_input_files")
    budget = MAX_INTERCHANGE_BYTES
    documents = []
    for path in args.inputs:
        document, used = _read(path, budget, interchange=True)
        documents.append(_batch(document))
        budget -= used
    policy = _read(args.policy, min(MAX_DOCUMENT_BYTES, budget))[0] if args.policy else None
    require(not args.policy or policy is not None, "invalid_policy")
    return store.ingest(documents, policy=policy, workflow_name=args.workflow)


def _run(args):
    if args.operation == "init":
        return HistoryStore.initialize(args.store, args.max_bytes)
    with HistoryStore(args.store, write=args.operation == "ingest") as store:
        if args.operation == "ingest":
            return _ingest(args, store)
        if args.operation == "list":
            filters = {key: getattr(args, key) for key in (*SCOPE_FILTERS, *ROW_FILTERS, "after", "before")
                       if getattr(args, key) is not None}
            return {"schema_version": 1, "snapshots": store.list(filters, limit=args.limit)}
        snapshots = store.load(args.snapshots)
        conflicts = store.conflicts(args.snapshots)
        if args.operation == "show":
            return {"schema_version": 1, "snapshot": snapshots[0], "historical_conflicts": sorted(conflicts)}
        if args.operation == "compare":
            return compare(*snapshots, conflicts=conflicts)
        return trends(snapshots, conflicts=conflicts)


def main(argv, stdout, stderr):
    args = _parser().parse_args(argv)
    try:
        result = _run(args)
        output = (render_markdown(result) if getattr(args, "format", "json") == "markdown"
                  else canonical_json(result) + "\n")
    except EvidenceError as exc:
        if str(exc).endswith("unsupported_schema_version"):
            print(canonical_json({"error": "UNSUPPORTED_SCHEMA", "diagnostic": str(exc)}), file=stderr)
            return 8
        print(canonical_json({"error": "INVALID", "diagnostic": str(exc)}), file=stderr)
        return 2
    except StorageError as exc:
        print(canonical_json({"error": exc.status, "diagnostic": str(exc)}), file=stderr)
        return EXIT_STORAGE[exc.status]
    except OSError:
        print("UNREADABLE: a required local input could not be read", file=stderr)
        return 3
    return _write_output(output, args.output, stdout, stderr)
