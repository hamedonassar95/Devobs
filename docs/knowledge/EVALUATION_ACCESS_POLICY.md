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

## Operation-aware validator

The checked-in policy uses schema version 1. The positional CLI and
`load_policy` continue to provide the legacy read-only allowlist. They never
turn a scoped grant into a legacy read. For future reviewed policies, the
schema in `scripts/check_evaluation_access_policy.py` accepts version 2 with
the existing four fields and a required `grants` array. An empty array grants
no scoped operations.

Each grant has exactly `repository`, `revision`, `project`, `path`, and
`operation`. The scoped validator accepts `hamedonassar95/Devobs`, a full
lowercase commit SHA, and `DEVOBS`. `check_scoped_access` takes a trusted
`ApprovalContext` with these coordinates. The enclosing application must
authenticate the caller, verify the checked-out revision and trusted policy,
and establish that the owner approved and merged the grant. The validator
does not infer authorization from a request or expose scoped CLI flags.

| Operation | Required target metadata |
| --- | --- |
| `READ` | Existing unlinked regular file |
| `CREATE` | Absent leaf under existing unlinked directories |
| `MODIFY` | Existing unlinked regular file |
| `EXECUTE` | Existing unlinked entry point and exact reviewed execution bundle |

An `EXECUTE` grant includes an `execution` object with exactly `cwd`,
`runtime_digest`, `dependency_digests`, `argv`, `inputs`, and `outputs`.
The working directory is `.` or a literal repository-relative directory.
Runtime and dependency pins use lowercase `sha256:` digests. The exact
argument vector and ordered input and output lists are bound to the grant.
The input list includes the entry point. Every input needs its own `READ`
grant and every output needs a `CREATE` or `MODIFY` grant, specified as a
`path` and `operation` pair. All grants must match the same context.

Scoped checks apply global restricted-path denials before inspecting target
metadata, including case aliases and ancestor or descendant collisions. They
also reject Git internals, common secret-bearing paths, and writes to the
policy JSON. Owner review must exclude all secrets.

Before opening the policy, the scoped validator checks each directory from
the filesystem anchor to the supplied workspace root. It anchors relative
roots at the current working directory and rejects parent traversal, symbolic
links, and reparse points along the entire chain. It uses the checked absolute
root for the remaining metadata checks. The positional CLI retains the
legacy read interface.

Validation reads only the policy and checks path metadata. These checks are
point-in-time. Callers must authenticate the checkout and approval context,
prevent path replacement between validation and use, and enforce the actual
input set and runtime isolation independently.

## Proposed `AI_INFRASTRUCTURE` access scope

**Status `AI_INFRASTRUCTURE_SCOPE_PENDING_OWNER_REVIEW`.** The inventory below
was recorded from Git tree path metadata at
`aeaec91fe35fef3afdb59e0dcbc00fa7dc55ba26`. This Markdown proposal grants no
access. The checked-in JSON has no scoped or execution grants. The existing
allowlist, restricted paths and evaluation permissions remain authoritative.
Activation requires a separately approved, reviewed and merged grant policy.

### Proposed authorization rules

1. Resolve the repository, reviewed revision and project from trusted
   authorization context. The proposed repository is `hamedonassar95/Devobs`
   and the project is `DEVOBS`. A request-supplied project ID or capability
   name conveys no access. `CINEFORGE_AI` can be an abstract routing target
   in synthetic tests and has no filesystem or provider grant.
2. Validate the literal path before lookup or filesystem access. Apply the
   global restricted-path and secret denials first. Deny ambiguous spellings,
   traversal, directory operands, globs, linked targets, linked parents and
   multiply linked files. The separate existing raw-byte integrity exception
   stays within its existing authorization boundary.
3. Require an active owner-approved grant for the exact repository, project,
   revision, path and operation. Default to `DENY`. `READ`, `CREATE`,
   `MODIFY` and `EXECUTE` are separate permissions. `CREATE` requires an
   absent leaf and verified in-root parents and uses exclusive file creation.
   `MODIFY` requires an existing regular file. Revalidate filesystem metadata
   when opening files. Treat the path validator as a procedural check
   unless execution isolation independently enforces these boundaries.
4. Require separate approval for each `EXECUTE` bundle. Bind the approval to
   the source SHA, working directory, runtime and dependency pins, exact
   argument vector, and reviewed literal inputs and outputs. Review imports,
   subprocesses, startup and tool configuration, Git metadata access,
   fixtures and environment-dependent reads. Deny the entire run on an
   unapproved, unsafe or unresolved input. Use offline synthetic fixtures and
   a workspace with restricted artifacts and secrets excluded. Any changed
   invocation, revision or input set needs review before execution.

### Existing path inventory and proposed operations

These are candidates for the Model Router review. Source roles are inferred
from filenames and existing approved documentation. The review must confirm
reuse and look for embedded routing logic before approving any new module.
Any operation absent from a row is denied by this proposed scope.

| Literal path | Proposed operations | Purpose |
| --- | --- | --- |
| `models/README.md` | READ | Model namespace and capability documentation candidate |
| `docs/AI_MODEL_STRATEGY.md` | READ | Model selection and capability strategy |
| `docs/AI_INTELLIGENCE_CORE.md` | READ | Intelligence architecture |
| `docs/AI_GOVERNANCE_2027.md` | READ | Approval and advisory policy |
| `docs/AI_PROVIDER_RESILIENCE.md` | READ | Availability and provider cost controls |
| `docs/ai/AI_PROVIDER_EVALUATION.md` | READ | Offline evaluator contract |
| `scripts/devobs_intelligence/__init__.py` | READ | Package import boundary |
| `scripts/devobs_intelligence/adviser.py` | READ | Existing recommendation entry point candidate |
| `scripts/devobs_intelligence/contracts.py` | READ | Existing typed contracts candidate |
| `scripts/devobs_intelligence/policy.py` | READ | Existing policy and approval candidate |
| `scripts/devobs_intelligence/tenant_scope.py` | READ | Project and tenant boundary candidate |
| `scripts/devobs_intelligence/openai_error_diagnosis.py` | READ | OpenAI adapter boundary |
| `scripts/devobs_intelligence/gemini_error_diagnosis.py` | READ | Gemini adapter boundary |
| `scripts/devobs_intelligence/local_model_error_diagnosis.py` | READ | Local model adapter boundary |
| `devobs/ai_evaluation/__init__.py` | READ | Evaluator import boundary |
| `devobs/ai_evaluation/engine.py` | READ | Offline scoring candidate |
| `devobs/ai_evaluation/models.py` | READ | Evaluator data contracts |
| `devobs/ai_evaluation/pricing.py` | READ | Offline pricing and unknown-cost treatment |
| `devobs/ai_evaluation/gate.py` | READ | Offline quality and cost gate |
| `devobs/ai_evaluation/mocks.py` | READ | Offline provider stand-ins |
| `tests/test_intelligence_contracts.py` | READ | Existing contract test conventions |
| `tests/test_intelligence_policy.py` | READ | Existing policy test conventions |
| `tests/test_openai_error_diagnosis_provider.py` | READ | Adapter test candidate |
| `tests/test_gemini_error_diagnosis_provider.py` | READ | Adapter test candidate |
| `tests/test_local_model_error_diagnosis_provider.py` | READ | Adapter test candidate |
| `tests/ai_evaluation/test_contract.py` | READ | Evaluator contract test candidate |
| `tests/ai_evaluation/test_engine.py` | READ | Evaluator scoring test candidate |
| `tests/ai_evaluation/test_security.py` | READ | Evaluator isolation test candidate |
| `.github/workflows/ci.yml` | READ | Existing hosted CI and scanner pins |
| `.github/workflows/reusable-python-ci.yml` | READ | Existing Python test entry point |
| `.github/workflows/ai-code-review.yml` | READ | PR-triggered AI budget gates |
| `.github/workflows/pr-agent.yml` | READ | PR-triggered agent gates |
| `.github/workflows/ai-provider-preflight.yml` | READ | Provider preflight triggers |
| `.github/workflows/ai-provider-circuit-breaker.yml` | READ | Provider resilience triggers |
| `requirements-dev.lock` | READ | Pinned security tool dependencies |
| `README.md` | READ, MODIFY | Link the router if implemented |
| `STATE.md` | READ, MODIFY | Record verified offline results and existing gates |
| `docs/MILESTONE_LEDGER.json` | READ | Check for prior work and merged evidence |
| `apps/ai-intelligence-console/src/data/capabilities.ts` | DENY | Console capability inventory candidate outside this scope |
| `models/docker-compose.yml` | DENY | Live local-model runtime configuration |
| `scripts/devobs_intelligence/run_live_diagnosis_cases.py` | DENY | Live diagnosis entry point |
| `examples/ai_evaluation/provider_cases.json` | DENY | Router tests use independent fixtures |
| `examples/ai_evaluation/pricing.json` | DENY | Router tests use independent pricing fixtures |

### Conditional Model Router write scope

No dedicated router, catalog, router test or router architecture document
was identified by filename at the reviewed base. Create the following paths
only if the source review confirms a gap. Review of the new source and test
requires `READ` after creation. An existing equivalent module can replace a
proposed path through a new, explicit `MODIFY` review.

| Literal path | Proposed operations | Purpose |
| --- | --- | --- |
| `scripts/devobs_intelligence/model_router.py` | CREATE, READ | Typed policy-first recommendation and deterministic ranking |
| `scripts/devobs_intelligence/model_catalog.py` | CREATE, READ | Abstract capabilities and clearly labeled synthetic profiles |
| `tests/test_intelligent_model_router.py` | CREATE, READ | Independent synthetic tests with inline fixtures |
| `docs/architecture/INTELLIGENT_MODEL_ROUTER.md` | CREATE, READ | Architecture, limits and verification |

The router would enforce project, provider, capability, modality, privacy,
budget, latency, availability and human-approval requirements before scoring.
It would reject missing mandatory metadata and use deterministic ranking and
tie-breaking. Routing produces an advisory decision without an execution
entry point. Provider adapters stay outside the test import graph.

### Execution candidates for separate approval

The `EXECUTE` grant set is empty. Review these candidate commands from the
repository root at the future reviewed source SHA.

```sh
python3 -B -m unittest tests/test_intelligent_model_router.py
python3 -B -O -m unittest tests/test_intelligent_model_router.py
python3 -B -m bandit scripts/devobs_intelligence/model_router.py scripts/devobs_intelligence/model_catalog.py
git diff --check HEAD -- scripts/devobs_intelligence/model_router.py scripts/devobs_intelligence/model_catalog.py tests/test_intelligent_model_router.py docs/architecture/INTELLIGENT_MODEL_ROUTER.md README.md STATE.md
```

- `unittest` candidates require the exact test, router, catalog and
  `scripts/devobs_intelligence/__init__.py`, the pinned interpreter, and the
  reviewed standard-library import graph. Review every additional import or
  fixture path before approval. The test must work with network and provider
  entry points unavailable.
- Bandit requires the two source files, the exact version and dependency
  hashes from `requirements-dev.lock`, and review of tool startup, config
  discovery and plugins. The invocation uses an approved offline installation.
- Git verification requires the named paths and the reviewed Git index,
  object and configuration inputs for the exact comparison. Stage each new
  file before running the scoped diff check. No history scan is proposed.
- Existing hosted CI and CodeQL remain the verification path for full checks.
  Local repository-wide test discovery, linting and scans are outside this
  scope. The local milestone checker and its tests need their own reviewed
  invocation and transitive inputs, including gate-source file metadata.

Every literal listed in `restricted_files` remains globally denied to this
scope for all operations, including indirect reads by tools or subprocesses.

## DEV-011 owner decision package

**`AI_INFRASTRUCTURE_SCOPE_PENDING_OWNER_REVIEW`.** This request narrows the
candidate inventory from PR #820 for the offline work below. The checked-in
policy remains schema version 1 with all 49 allowlist entries and seven
restricted paths. Active execution grants are empty. This package records a
proposed scope and gives no authority to read the newly requested files,
create implementations, or run their future commands. Approval must be
recorded separately and any grant policy must be reviewed and merged.

### Evidence at the reviewed base

- **VERIFIED (approved documentation).** The README documents an offline provider-evaluation
  harness with synthetic provider behavior and explicit `UNKNOWN` pricing.
  The Knowledge Decision Gateway documents project-scoped retrieval
  recommendations. These establish adjacent designs. [Provider evaluation](../../README.md#ai-provider-evaluation-offline-harness)
  · [Knowledge Decision Gateway](KNOWLEDGE_DECISION_GATEWAY.md)
- **VERIFIED (merged code).** PR #821 added the backwards-compatible scoped validator. PR
  #822 added workspace-root ancestry checks before opening policy. The
  validator's approval matching and metadata checks are available for reuse
  at the access boundary. [PR #821](https://github.com/hamedonassar95/Devobs/pull/821)
  · [PR #822](https://github.com/hamedonassar95/Devobs/pull/822)
- **VERIFIED (Git tree metadata).** At
  `2011937fa0314f263cd7747bf15de206388760a4`, the twelve read candidates below
  exist and the six conditional create paths are absent. File names identify
  candidates only. Their contents and suitability for reuse are **UNVERIFIED**.

### Decision 1 — literal source review

Request `READ` only for the following paths in `hamedonassar95/Devobs`, bound
to project `DEVOBS` and the reviewed base above. Read the relevant
documentation first. Inspect a source path only when needed to verify an
interface or avoid duplicate work. Any additional candidate from PR #820
requires a fresh request for its exact path and purpose.

| Literal path | Operation | Review purpose |
| --- | --- | --- |
| `docs/AI_MODEL_STRATEGY.md` | READ | Check existing model and capability decisions |
| `docs/AI_INTELLIGENCE_CORE.md` | READ | Identify the recommendation boundary |
| `docs/ai/AI_PROVIDER_EVALUATION.md` | READ | Confirm offline evaluator interfaces and fixture limits |
| `scripts/devobs_intelligence/__init__.py` | READ | Check package initialization before proposing imports |
| `scripts/devobs_intelligence/adviser.py` | READ | Check for existing advisory selection behavior |
| `scripts/devobs_intelligence/contracts.py` | READ | Identify reusable typed contracts |
| `scripts/devobs_intelligence/policy.py` | READ | Identify existing approval and decision rules |
| `scripts/devobs_intelligence/tenant_scope.py` | READ | Check the project boundary contract |
| `devobs/ai_evaluation/models.py` | READ | Check synthetic model representations |
| `devobs/ai_evaluation/pricing.py` | READ | Check explicit unknown-cost behavior |
| `devobs/ai_evaluation/engine.py` | READ | Check deterministic simulation and scoring behavior |
| `devobs/ai_evaluation/mocks.py` | READ | Check existing offline provider stand-ins |

### Decision 2 — conditional implementation paths

Review the verified gaps and select only the needed rows. `CREATE` applies
to an absent leaf under reviewed parents. `READ` is a separate grant for the
resulting file at the reviewed candidate revision. The proposed future
implementation scope has no `MODIFY` paths. Reusing an existing implementation
through an edit requires a separate exact `MODIFY` request and purpose.

| Literal path | Requested operations | Purpose |
| --- | --- | --- |
| `scripts/devobs_intelligence/model_router.py` | CREATE, READ | Apply policy and deterministic ranking to offline recommendations |
| `scripts/devobs_intelligence/model_catalog.py` | CREATE, READ | Hold the synthetic provider capability registry and abstract model profiles |
| `scripts/devobs_intelligence/model_cost_controller.py` | CREATE, READ | Enforce synthetic budgets and explicitly reject unknown cost |
| `scripts/devobs_intelligence/model_router_simulation.py` | CREATE, READ | Replay deterministic in-memory scenarios against the three offline contracts |
| `tests/test_intelligent_model_router.py` | CREATE, READ | Verify the four contracts with independent inline synthetic fixtures |
| `docs/architecture/INTELLIGENT_MODEL_ROUTER.md` | CREATE, READ | Record the offline interface, evidence, and limits in one document |

The router would recommend a model only when policy, capability and budget
allow it. The registry would label capabilities and values as synthetic.
The cost controller would compare synthetic units against explicit limits.
The simulation would compare repeatable outcomes with fixed scenarios.
Provider adapters, live prices, evaluation datasets and artifacts, secrets,
and persistent outputs are outside this package. Global restricted-path
denials retain precedence throughout.

### Decision 3 — execution and enforcement

The requested `EXECUTE` set is empty. Once candidate code is frozen, the
owner can consider separate normal and optimized test bundles, each with a
pinned interpreter and one exact test path. Initial command candidates are
`python3 -S -B -m unittest tests/test_intelligent_model_router.py` and
`python3 -S -B -O -m unittest tests/test_intelligent_model_router.py`.
Review the selected test, every actual imported source or package
initializer, the interpreter and standard-library inputs, and the exact
stdout, stderr, or temporary outputs before requesting either grant. Any
additional input, command variant, local scanner or diff invocation needs
its own reviewed bundle. [Python invocation](https://docs.python.org/3/using/cmdline.html)

The trusted caller must authenticate the requester and resolve the project
from its authorization system. It must verify the repository identity and
exact checked-out commit and check the grant against owner approval retained
in a trusted review record. Bind approval to the subject, repository,
revision, project, exact path and operation, and purpose. Verify that the
grant policy is the reviewed, merged version before passing the trusted
context to the validator. Request fields and draft text convey no authority.

For any later execution, also bind the working directory, runtime and
dependency digests, exact argument vector, and ordered literal inputs and
outputs. The caller must enforce a restricted-data and secret-free checkout,
network isolation, immutable read inputs, and bounded task-owned writes.
It must prevent path replacement between metadata validation and use and
capture only approved output. The validator provides a point-in-time
check. The runtime must enforce the boundary independently.

## DEV-014 synthetic trusted authorization gateway

`scripts/trusted_authorization_gateway.py` models the decision the trusted
caller would need to make before passing context to the scoped validator.
It accepts only `READ` requests for literal `synthetic-fixtures/` text paths.
No fixture files are needed. The prototype runs on in-memory values and
produces a bounded decision code. It reads and writes no files, starts no
process, calls no network service, and issues no policy grant.

- `AuthorizationRequest` carries untrusted target repository, source
  revision, project, path, operation, and purpose. Identity claims and
  approval evidence arrive separately from the synthetic fixture harness.
- `SyntheticTrustContext` supplies a synthetic authenticated subject, a
  reviewed checkout, a separately pinned synthetic policy version and
  revision, a configured synthetic owner, and a verified approval reference.
  The fixture supplies the verification results. The gateway performs no
  authentication or independent verification of an approval record.
- `SyntheticOwnerApproval` binds the subject and exact request to that
  policy identity and an issuance and expiration window. The owner must
  match the configured authority and differ from the subject. The record
  must match the independently supplied reference and affirm the request.
  The decision also requires `issued_at <= now < expires_at`, using integer
  UTC seconds supplied by the harness.

**VERIFIED (synthetic only).** The focused tests exercise exact matching,
default denial, owner separation, missing and unverified context, distinct
checkout and policy revisions, and expiration. They use synthetic identities
and approval records and check that the decision launches no operation.

**UNVERIFIED (production authentication and runtime enforcement).** A
production caller would have to authenticate subjects, verify the complete
approval record against a trusted owner source, pin the source checkout and
policy independently, and enforce the approved read at use time. The
existing operation-aware validator remains the metadata boundary for future
integration. Importing or invoking it in this prototype would introduce
filesystem checks. The current policy and schema remain in place, the 12
candidate paths remain unauthorized, and `AI_INFRASTRUCTURE` stays inactive.

**User-supplied review evidence.** The owner reported an independent Copilot
review for DEV-012 with a GO for the documentation-only DEV-011 package and
no active grants. Repository review metadata for that assessment is
**UNVERIFIED**. The report confers no authority on this prototype or on future
source discovery.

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
