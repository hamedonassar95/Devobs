"""Export a KI development workspace from independently authored fixtures."""

import argparse
import os
import sys

from validate_ki_development_workspace import (
    MANIFEST,
    WorkspaceError,
    add_contract_arguments,
    check_contract,
    directory,
    expected_contract,
    external_path,
    inventory,
    load_artifacts,
    manifest_bytes,
)


def write_file(descriptor, name, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=descriptor), "wb") as stream:
        stream.write(data)


def export_workspace(source, destination, source_commit, pins):
    check_contract(source_commit, pins)
    source_path = external_path(source)
    target = external_path(destination)
    if target.is_relative_to(source_path):
        raise WorkspaceError("destination must be outside the input directory")
    with directory(source_path) as inputs:
        inventory(inputs, complete=False)
        payloads = load_artifacts(inputs, pins)
        inventory(inputs, complete=False)

    with directory(target.parent) as parent:
        try:
            os.mkdir(target.name, 0o700, dir_fd=parent)
        except FileExistsError:
            raise WorkspaceError("destination already exists") from None
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        descriptor = os.open(target.name, flags, dir_fd=parent)
        try:
            for name, data in payloads.items():
                write_file(descriptor, name, data)
            inventory(descriptor, complete=False)
            write_file(descriptor, MANIFEST, manifest_bytes(source_commit, pins))
        finally:
            os.close(descriptor)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("inputs")
    parser.add_argument("destination")
    add_contract_arguments(parser)
    args = parser.parse_args()
    try:
        source_commit, pins = expected_contract(args)
        export_workspace(args.inputs, args.destination, source_commit, pins)
    except WorkspaceError as exc:
        print(f"DENIED: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("DENIED: workspace filesystem operation failed", file=sys.stderr)
        return 1
    print("EXPORTED: synthetic development workspace")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
