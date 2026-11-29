# Knowledge evaluation access policy

## Development-agent access

For knowledge evaluation work, use the exact repository-relative source,
documentation and metadata file allowlist in
[access_policy.json](../../knowledge/evaluation/access_policy.json). An
unlisted file is denied. Add necessary paths through an explicit reviewed
policy update. Discover dataset paths only through Git tree metadata or
documented manifests. Both V1 and V2 frozen JSONL pairs and their historical
reports are restricted to raw-byte integrity verification where authorized.

Before reading, searching or indexing content with any tool, enumerate the
exact files and check each one. Use those same literal filenames as tool
operands. Prohibit directory operands, globbing, unrestricted recursive
search, repository-wide indexing, and inspection of sealed records through
working files, Git history, logs, artifacts, or cached outputs. Use independent
synthetic fixtures for development experiments. The existing hosted CI lane
retains its development-only selector and raw-byte fingerprint checks under
[CI isolation](EVALUATION_CI_ISOLATION.md). For incident-remediation sessions
with a stricter no-read rule, use synthetic-only focused checks and omit any
local tests that open the mixed JSONL inputs.

```sh
python3 scripts/check_evaluation_access_policy.py README.md scripts/knowledge_evaluation_access.py
```

The validator checks literal case-sensitive allowlist membership and uses
filesystem metadata to reject missing targets, directories, symlinks and
multiply linked files. It rejects absolute paths, empty or dot segments,
backslashes, traversal, globs, and platform-specific or ambiguous spellings.
It opens only the reviewed policy JSON. A successful result is a procedural
check at one point in time. It cannot enforce arbitrary external agent tools
or unrestricted shell commands, bind a later open to the checked file, or
provide physical isolation or confidentiality. Treat the policy and repository
root as trusted review inputs.

If any restricted records appear, stop the operation and development work.
Report the path, operation and affected run or session identifier to the owner
without copying records or raw output. Leave the files intact and await the
owner's containment and restart decision. Do not recover contaminated context
for subsequent development.

## Development-only workspace paths

The eight entries below take effect for development-agent access after owner
approval and merge to main. The six workspace files may be listed before
creation. Runtime access validation still denies missing targets and requires
an unlinked regular file at each literal path.

| Literal path | Justification |
| --- | --- |
| `scripts/export_ki_development_workspace.py` | Review the deterministic exporter for approved development inputs. |
| `scripts/validate_ki_development_workspace.py` | Review the fail-closed validator for the exported workspace. |
| `knowledge/evaluation/development_workspace.schema.json` | Review the machine-readable export manifest schema. |
| `knowledge/evaluation/development_workspace.json` | Review approved paths, versions, counts and fingerprints in the workspace contract. |
| `tests/test_ki_development_workspace.py` | Verify the exporter and validator with independent synthetic fixtures. |
| `docs/knowledge/DEVELOPMENT_ONLY_WORKSPACE.md` | Review the operating instructions, runtime boundary and approval conditions. |
| `scripts/check_agent_spec.py` | Review the existing agent specification check for future verification. |
| `scripts/check_action_pins.py` | Review the existing GitHub Actions pin check for future verification. |

Listing an executable grants access to the literal file under the approved
policy. Before either verification script may run in the development session,
a separate reviewed inspection must identify its transitive file inputs,
including imports, subprocess inputs and configuration-dependent reads.
Approve each required input and the exact invocation before execution.
Directory operands, globs, recursive searches and unrestricted indexing
remain prohibited. Frozen evaluation artifacts retain their raw-byte-only
integrity exception.

## Future independent holdout

1. Store a fresh holdout outside the development repository in separate
   access-controlled storage or an isolated evaluator workspace. Keep it out
   of development checkouts, indexes, caches, logs and artifacts.
2. Use a separate evaluator identity with time-limited, read-only access to
   the specific holdout and narrowly scoped permission to publish approved
   aggregate results. Give development agents no direct or indirect access.
3. Freeze the candidate commit and exact configuration, including model or
   retriever version, thresholds, dependencies, and scoring and output
   contracts. Record their digests and the opaque holdout version before the
   evaluator gets access.
4. Require explicit human approval in the trusted execution platform, bound
   to the frozen candidate, holdout version, evaluator identity and run scope.
   Verify the boundary and approval before opening records. Revoke access
   after the run. Candidate changes require a new approval.
5. Publish aggregate results only. Suppress slices that could expose individual
   records. Keep per-record outputs, labels, text and debug traces inside the
   evaluator boundary. Record approval, inputs' identifiers and execution
   status as audit metadata without record content.

The design is pending separate review and implementation. Keep Gateway V2
optimization blocked until the incident remediation has been reviewed.
