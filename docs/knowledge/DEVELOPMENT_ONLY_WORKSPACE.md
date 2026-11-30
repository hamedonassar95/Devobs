# KI development-only workspace

The Linux exporter and validator work with independently authored synthetic
fixtures. The [workspace contract](../../knowledge/evaluation/development_workspace.json)
records `DATA_EXPORT_PENDING_HUMAN_APPROVAL`. A separately authorized data
custodian must prepare the real 80 development queries and 120 development
chunks and submit their provenance, exact paths and digests for owner review.
Real-artifact admission requires a reviewed activation. The development
session may use independent fixtures under the
[evaluation access policy](EVALUATION_ACCESS_POLICY.md).

## Export and validate

Use a dedicated input directory and a private, stable destination parent
outside the checkout. The input directory must contain exactly
`development-queries.jsonl` and `development-chunks.jsonl`. Use UTF-8 JSONL
with nonempty string fields `id`, `split` and `text`, unique IDs within each
file, and `split` equal to `development` on every row. The tool caps each
artifact at 4 MiB. Supply the reviewed source commit and independently
approved SHA-256 pins for these fixture bytes. The caller attests to the
fixture provenance and commit. The tools have no Git or approval service
dependency.

```sh
python3 scripts/export_ki_development_workspace.py /safe/input /safe/new-workspace \
  --synthetic --source-commit "$source_commit" \
  --queries-sha256 "$query_pin" --chunks-sha256 "$chunk_pin"
python3 scripts/validate_ki_development_workspace.py /safe/new-workspace \
  --synthetic --source-commit "$source_commit" \
  --queries-sha256 "$query_pin" --chunks-sha256 "$chunk_pin"
```

The export allowlist consists of the two payload filenames. Directory
inventory rejects any other input, including repository metadata, frozen
artifact filenames, credentials and transcripts, before reading the payloads.
The exporter and validator reject known frozen digests even under approved
filenames. Both verify the two approved SHA-256 pins before decoding records.
Directory and file operations use descriptors, no-follow opens, and regular
single-link file checks. See [Python filesystem APIs](https://docs.python.org/3/library/os.html#files-and-directories).

The exporter creates the destination exclusively and writes
[`manifest.json`](../../knowledge/evaluation/development_workspace.schema.json)
last. The manifest counts two payload artifacts and 200 total records. It
contains the source commit, format and access-policy versions, scope, literal
relative paths, and per-artifact digests and counts. The validator recomputes
the canonical manifest from the independently supplied commit and pins and
requires an exact inventory and valid payloads. Interrupted exports can leave
a directory that validation rejects. Use a new destination for a retry.

## Authorized custodian handoff

1. The owner separately authorizes the custodian and the exact source
   version, commit, preparation scope, and isolated access environment. The
   custodian prepares two development-only artifacts in that environment.
2. The custodian verifies each partition and count, computes SHA-256 from
   the final bytes, and stages the pair read-only in an approved location
   outside development workspaces. The handoff metadata records the exact
   relative names `development-queries.jsonl` and `development-chunks.jsonl`,
   counts of 80 and 120 respectively, and the distinct lowercase SHA-256
   digest of each file. The metadata also records `partition: development`,
   the source version and full source commit, the custodian identity, and an
   opaque reference to the preparation and provenance evidence.
3. The owner verifies the provenance, custodian authority, counts and
   digests independently. The owner records a decision in the trusted review
   system, scoped to the exact handoff, authorized recipient and permitted
   use. The `owner_approval_reference` in the handoff points to this
   decision. Obtain the reviewed handoff digest and reference independently
   from that system. Keep artifact bytes and custody evidence outside Git.
4. After approval, a separate reviewed implementation change must enable
   real-data admission and bind that decision to the permitted invocation.
   An independently verified runtime boundary is also required before
   Gateway V2 optimization resumes.

The [schema](../../knowledge/evaluation/development_workspace.schema.json)
defines `$defs.real_artifact_handoff` separately from the synthetic workspace
manifest. Handoff version 1 uses scope `real_development_artifact_handoff`.
References are compact printable ASCII identifiers without whitespace.
The reviewed digest is SHA-256 over canonical JSON encoded as ASCII, with
keys sorted at each level, compact separators, and no terminal newline.
A trusted intake must reject duplicate JSON keys before passing metadata
to `check_real_artifact_handoff`. The function checks in-memory metadata
against the independently supplied digest and decision reference. It does
not open payloads, verify the identity of the reviewer, or activate export.

The existing CLI continues to emit `synthetic_fixture` manifests only.
Fixture digests and successful synthetic checks carry no owner approval for
real artifacts. Until approved real artifacts are supplied and real admission
is separately reviewed, the status remains `DATA_EXPORT_PENDING_HUMAN_APPROVAL`.

## Runtime boundary

`RUNTIME_ISOLATION_UNVERIFIED` applies until an independent check in an
authorized environment verifies the separate runtime identity and confirms
all of the following:

- Mount only approved inputs read-only and provide a dedicated writable output
  directory.
- Deny access to the original checkout, Git history, and unrestricted host
  filesystems.
- Disable network access during evaluation and start with no inherited
  credentials.

### Local verification evidence

**VERIFIED (availability only, 2026-11-30):** A metadata-only probe of the
explicit local Unix Docker socket returned server version 29.9.2. The
reviewed KI contract and CI files supplied no approved immutable runtime
pin for this synthetic isolation check. Local runtime execution was
`NOT_RUN`. The 11 focused tests passed on Python 3.12 in normal and optimized
modes, including deterministic export, canonical manifest and artifact
integrity checks, and real-artifact handoff metadata checks.

| Runtime control | Result | Evidence required in a future authorized run |
| --- | --- | --- |
| Read-only approved inputs | `NOT_RUN` | Read the synthetic input. Attempt a harmless write to a file whose synthetic permissions would otherwise allow it and confirm the read-only mount rejects the write. |
| Dedicated writable output | `NOT_RUN` | Write and verify a known output marker. Review the actual mount list and confirm writes elsewhere fail. |
| Original checkout inaccessible | `NOT_RUN` | Check the mount sources and targets, and verify an unmounted synthetic host sentinel is invisible from the runtime. |
| Git history inaccessible | `NOT_RUN` | Confirm the checkout and Git metadata are excluded. Use a synthetic Git directory canary to verify absence without opening original history. |
| No inherited credentials | `NOT_RUN` | Verify the environment allowlist, absence of a harmless parent-only marker, and exclusion of credential mounts and runtime sockets. |
| Network disabled | `NOT_RUN` | Confirm the runtime's network mode, absence of external interfaces and routes, and denial of a synthetic test-local peer. |
| Separate non-root runtime identity | `NOT_RUN` | Verify the effective UID and identity mapping inside the runtime. |
| Resource limits | `NOT_RUN` | Verify effective CPU, memory, and process limits with bounded canaries. |
| Clean environment and process termination | `NOT_RUN` | Check the minimal environment and working directory. Verify a bounded timeout stops and reaps a synthetic child and leaves the probe terminated. |

Record the exact source SHA, approved immutable runtime pin, invocation
scope, and per-control results after a run in an authorized environment.
Use disposable synthetic inputs and report content-free evidence. The
focused workspace suite verifies the export contract locally and in hosted CI.
Runtime isolation remains `RUNTIME_ISOLATION_UNVERIFIED`.
A directory, sparse checkout, or ignore rule alone cannot establish runtime isolation. Keep
Gateway V2 optimization blocked until the real artifacts and runtime boundary
are independently verified and approved. The existing sealed V2 partition
remains `EXPOSED_NOT_INDEPENDENT`.
