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

### Approved immutable pin and canary results

**VERIFIED (local synthetic run, 2026-11-30).** The owner approved this exact
`linux/amd64` image for the nine synthetic controls on the local Unix Docker
endpoint. The image was absent locally before approval and is now available.
Docker Official Images lists Python 3.12.16 on Debian slim Bookworm at
upstream commit `3d7e95597e56a415d9e4abc0f15877e005d2cb2e`. Docker Hub
metadata binds the versioned tag to this platform manifest.
[Docker Hub metadata](https://hub.docker.com/v2/repositories/library/python/tags/3.12.16-slim-bookworm) ·
[Official Dockerfile](https://github.com/docker-library/python/blob/3d7e95597e56a415d9e4abc0f15877e005d2cb2e/3.12/slim-bookworm/Dockerfile)

```text
docker.io/library/python:3.12.16-slim-bookworm@sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d
```

- Reviewed source commit `81def4e21f1b2b18a9e424b442ddc09ecd576c0d`.
- Docker Engine `29.9.2` on the explicit local Unix socket.
- Local image ID `sha256:f4a31709c79ea38eafccf1234211e87d36625b5f9752d3df28319b43b48c0f23`.
- Synthetic canary source SHA-256 `6b690f0985946f07c7cff1a12499267d8016338edeb13b79764ceb919778fc4a`.

Docker created the container with `--pull=never`, a read-only root,
`--network=none`, a private cgroup namespace setting, UID and GID `65532`,
all capabilities dropped, and no privilege escalation. The inspected
mount list contained exactly the synthetic read-only input and disposable
writable output. The probe ran with a clean environment, a bounded timeout,
and container logging disabled. Cleanup verified that the uniquely labeled
canary container was absent after the run.
[Docker create](https://docs.docker.com/reference/cli/docker/container/create/) ·
[Docker bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)

| Runtime control | Result | Observed synthetic evidence |
| --- | --- | --- |
| Read-only inputs | PASS | Read a known fixture and got `EROFS` attempting to write it despite writable fixture permissions. |
| Dedicated writable output | PASS | Wrote and verified the output marker, confirmed a read-only root filesystem, and got `EROFS` on a root-filesystem write probe. |
| Original checkout exclusion | PASS | Two synthetic bind mounts were present. The checkout path and an unmounted synthetic host sentinel were absent. |
| Git-history exclusion | PASS | The original checkout path, an external synthetic Git marker, and Git metadata paths in the mounted inputs were absent. |
| Credential exclusion | PASS | A benign launcher-only environment marker was absent. The mount inspection found only the two synthetic binds and the runtime socket paths were absent. |
| Network denial | PASS | Docker reported network mode `none`. The process saw only loopback and no routes on another interface. |
| Non-root execution | PASS | The effective UID and GID were both `65532`. |
| CPU, memory and process limits | FAIL | Configured limits were 0.5 CPU, 128 MiB memory and 32 PIDs. The process's effective cgroup reported 2 CPU, 8 GiB memory and no PID cap. |
| Clean environment and process termination | PASS | Exactly the approved environment keys and working directory were present. A timed child was terminated and reaped. The container exited with the expected failure status for the failed resource check, and cleanup passed. |

The daemon reported cgroup driver `none`, version 2, and CPU quota,
memory limit and PID limit support flags all false. Docker's container
configuration still reported the requested caps. The canary queried the
controller files for its own cgroup membership and obtained
`cpu.max=200000 100000`, `memory.max=8589934592`, `memory.swap.max=max`,
and `pids.max=max`. An approved local runtime that enforces cgroup limits
is required before rerunning the full synthetic matrix.
[Docker resource constraints](https://docs.docker.com/engine/containers/resource_constraints/) ·
[Linux cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)

The failed control leaves `RUNTIME_ISOLATION_UNVERIFIED`. Real-artifact
admission remains `DATA_EXPORT_PENDING_HUMAN_APPROVAL`.

### Hosted synthetic verification lane

The canary in `tests/test_ki_development_workspace.py` runs within the existing
Python 3.12 pull-request validation job on standard GitHub-hosted
`ubuntu-24.04` for this feature branch. The repository is public and the
standard runner has free compute. The canary adds no runner, workflow,
artifact upload, or cache. Its Docker client selects only the local Unix
socket and starts with an empty client configuration and minimal environment.
[GitHub standard runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#standard-github-hosted-runners-for-public-repositories)

It pulls and checks the already-approved immutable `linux/amd64` Python
image, then starts with `--pull=never`, no network, a non-root identity,
a read-only root and inputs, and one dedicated writable output. Only
independent synthetic fixture paths are mounted. The exact limits requested
are 0.5 CPU, 128 MiB memory and 32 PIDs. The canary checks the effective cgroup
v2 values inside the container and reports nine control outcomes and scoped
cleanup. The evidence includes the run attempt, tested merge revision,
runner image, Docker and cgroup metadata, image digest and configuration
fingerprint. The probe emits only a sanitized notice and step summary.
[GitHub workflow variables](https://docs.github.com/en/actions/reference/workflows-and-actions/variables#default-environment-variables) ·
[Docker resource constraints](https://docs.docker.com/engine/containers/resource_constraints/)

The local failed-resource result remains in the workspace contract.
Hosted verification requires affirmative evidence for all nine controls on
an exact tested configuration. Real-artifact admission remains
`DATA_EXPORT_PENDING_HUMAN_APPROVAL`.

### Hosted canary evidence

**VERIFIED_RUNTIME_ISOLATION** for the exact GitHub-hosted synthetic run
below. The local resource-limit failure remains separately recorded.

- PR head `e17e2a20a10286404d213863486a941357af03ca` and tested merge commit `72afc54a1e9cb4737876dcfc77339b93a0eb6c4b`.
- Standard `ubuntu-24.04`, `linux/amd64`, runner image `20261122.23.1`,
  GitHub Actions runner `GitHub Actions 1000035140`, Python 3.12.
- Docker `28.0.4`, cgroup v2, driver `systemd`.
  CPU quota, memory limit and PID limit support were reported available.
- Approved image `docker.io/library/python:3.12.16-slim-bookworm@sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d`.
- Tested configuration SHA-256 `0e13d80d2dd09c102dbfe1bba792e2a2bc26701786dede32e9180c0667505799` and canary
  source SHA-256 `f62de4b326c02b8ed45bd96076cbf23d177e3e6f4ecf6bc0ec10466e283d7ca9`.
- Run `46423924309`, attempt `1`, job `141866020560`.
  Its sanitized check annotation carried the matrix, effective values,
  and scoped cleanup result. [Hosted canary job](https://github.com/hamedonassar95/Devobs/actions/runs/46423924309/job/141866020560)

| Control | Result | Effective evidence |
| --- | --- | --- |
| Read-only inputs | PASS | Fixture read succeeded and write returned `EROFS`. |
| Dedicated writable output | PASS | Output marker verified and root write returned `EROFS`. |
| Original checkout exclusion | PASS | Synthetic-only mounts verified. Checkout and host sentinel were absent. |
| Git-history exclusion | PASS | Git paths and the synthetic unmounted Git marker were absent. |
| Credential exclusion | PASS | Parent-only environment marker and runtime socket paths were absent. |
| Network denial | PASS | Network mode `none`, loopback only, and no non-loopback routes. |
| Non-root execution | PASS | Effective UID and GID were both `65532`. |
| CPU, memory and PID enforcement | PASS | The process cgroup reported `cpu.max=50000 100000`, `memory.max=134217728`, and `pids.max=32`, matching the requested limits. |
| Clean environment and process termination | PASS | Allowlisted environment, bounded child termination and reap, and expected container exit. |

Scoped cleanup verified that the uniquely labeled container was absent.
The recorded result applies to this run, configuration, and image digest.
Real-artifact release continues to require separate approval and reviewed
activation. Gateway V2 remains blocked.
