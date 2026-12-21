# Central CI evidence

## Verified source contracts

The engine converts explicitly supplied Actions and NOOR records into a versioned interchange format. It reuses Devobs' strict JSON parser, canonical serializer, digest function, and known-pattern redaction check. The existing status reader, log classifier, quality gate, and repository readiness policies retain their current interfaces. [Integration control utilities](../devobs/integration_control/security.py) · [Existing quality gate](ai-quality-gate.md) · [Read-only status reader PR #777](https://github.com/hamedonassar95/Devobs/pull/777)

| Source kind | Required payload | Optional or unavailable |
| --- | --- | --- |
| `github_actions` | `run.repository.full_name`, `run.head_sha`, `run.id`, `run.run_attempt`, and a `jobs` response with `total_count` and `jobs`. Each job needs `id`, `name`, and `status`. | Job and run conclusions, run status, and job start/end times may be absent or null. If a job includes a run ID, attempt, or head SHA, it must match the supplied run. Use a single-attempt jobs response. |
| `noor_browser` | `records` containing all nine fields of NOOR's approved browser evidence v1 record. The adapter assigns the repository from the fixed source contract. | `classifications` from the upstream fixture is ignored. An operator can attach a bounded `execution_id` to the payload to distinguish actual repeated local runs. Workflow IDs, timestamps and browser versions are unavailable from this contract. |

An input envelope has exactly `schema_version: 1`, `source_kind`, `provenance` and `payload`. GitHub repository labels normalize to lowercase and GitHub timestamps to UTC. Jobs represent individual workflow-job observations, with run status and run conclusion retained for context. Job success depends on job metadata. A job is not a test total. NOOR's declared browser engine is kept as a local environment label. Browser observations establish neither hosted execution nor browser versions or device coverage. [GitHub job metadata](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt) · [GitHub workflow run metadata](https://docs.github.com/en/rest/actions/workflow-runs#get-a-workflow-run-attempt)

**VERIFIED:** The NOOR contract and fixture were inspected read-only at PR #51's merge `89e279320e130876037c2fe696ffbb34ba69425b`. The synthetic examples in Devobs exercise the same contract. The Actions shape was checked against the attempt metadata and job response for the NOOR quality run. [NOOR PR #51](https://github.com/hamedonassar95/NOOR-AI/pull/51) · [Merged NOOR contract](https://github.com/hamedonassar95/NOOR-AI/blob/89e279320e130876037c2fe696ffbb34ba69425b/test_browser_reliability_contract.py) · [Merged fixture](https://github.com/hamedonassar95/NOOR-AI/blob/89e279320e130876037c2fe696ffbb34ba69425b/tests/fixtures/browser_reliability_cases.json) · [Reviewed Actions run](https://github.com/hamedonassar95/NOOR-AI/actions/runs/50896538486)

## Identity, results, and provenance

- `check_id` hashes the canonical source kind, repository, component and check name. `execution_id` includes the revision, provenance, environment and source execution identity. Hosted identity includes the run, attempt and job IDs and uses the job ID rather than the label. Local identity uses the test identifier and the optional supplied execution ID. Without an execution ID, the same local test, revision and browser may represent one observation scope. Conflicting results in that scope remain conflicts.
- `evidence_id` hashes all known canonical fields except the three digest IDs. Equivalent observations deduplicate regardless of input order. Different records for the same execution remain available in the normalized output. Aggregation counts an execution once. A different result, non-null job conclusion, or hosted check identity within the same execution creates a conflict. The report retains evidence IDs and original conclusions for the variants.
- The result enum is PASS, FAIL, SKIPPED, BLOCKED, CANCELLED, PENDING, or UNKNOWN. For completed GitHub jobs, `success` passes, `failure`, `startup_failure`, and `timed_out` fail, `action_required` is blocked, and skipped and cancelled remain distinct. Missing or unsupported completed conclusions remain UNKNOWN. Recognized in-flight job states are PENDING even if a conclusion is supplied.
- NOOR failure categories and summary codes follow its source contract. A GitHub job timeout supplies a TIMEOUT category. Other GitHub failures report UNKNOWN because metadata alone is insufficient to diagnose a cause. Conflicting failure categories also remain UNKNOWN.
- A missing required field rejects the whole input batch. Canonical keys are always present. Null means unavailable when the source could provide a value, or not applicable when the source kind has no such field, such as a workflow ID for NOOR. UNKNOWN represents an unresolved result or category rather than a missing number. Zero duration is retained when supplied or measured by equal start and end times. `observed_at` is the supplied job completion timestamp in UTC, never the import time.

All imports are unauthenticated. Provenance records a source claim as synthetic or user supplied. Hosted source kind describes the intended execution environment and does not verify execution. There is no authenticated evidence tier in v1. The digests identify values, not signers or approvals. [Record and batch schema](../schemas/ci-evidence-v1.schema.json) · [Report and policy schema](../schemas/ci-evidence-report-v1.schema.json)

## Reports and required checks

The report separates evidence-record count, execution count, workflow jobs and browser observations. It groups counts by repository, revision, workflow run and attempt, environment, component, and result. A partial Actions page reports the number of distinct job IDs received and the source's declared total. Combine complete pages into one supplied attempt to remove the partial-page finding. The engine does not fetch missing pages.

A policy supplies `schema_version: 1` and `required_checks`, with exact source kind, repository, revision, run ID, attempt, environment, component, name and provenance for every required check. Include explicit null run fields for NOOR. Use one reviewed policy for the intended scope. Empty or omitted policy yields UNKNOWN. An explicit required failure yields FAIL. Required missing, skipped, blocked, cancelled, pending, unknown or conflicting evidence yields INCOMPLETE, as does a partial page within a required run's scope. PASS requires applicable successful evidence alone for every selector. Results describe supplied claims and never confer release authority. A hosted job cannot satisfy a policy requiring a local test, and one attempt cannot satisfy another.

## Offline runbook

Run from the Devobs root with Python 3.12, which is covered by the existing CI matrix. The engine adds no dependency.

| Command | Output |
| --- | --- |
| `python3 -m devobs.ci_evidence validate FILE [FILE ...]` | JSON validation receipt |
| `python3 -m devobs.ci_evidence normalize FILE [FILE ...]` | Canonical JSON batch |
| `python3 -m devobs.ci_evidence summarize FILE [FILE ...] [--policy FILE]` | Deterministic JSON report |
| `python3 -m devobs.ci_evidence report FILE [FILE ...] [--policy FILE]` | Deterministic Markdown report |

For explicitly authorized on-demand Actions metadata, use the separate [collection command and policy](CI_EVIDENCE_COLLECTION.md).

Commands read raw source envelopes or canonical batches. Output goes to stdout unless `--output FILE` is supplied. The destination must not exist. Exit 0 means the operation completed, even if the assessment is FAIL. Exit 2 reports invalid input or usage, 3 means an explicit input file could not be read, and 4 means output could not be written. Use the sanitized diagnostic and input/record index to fix a malformed batch. Rerun the operation after correcting the supplied file. No directory discovery, credential lookups, browser access, or telemetry occurs. [Python argparse](https://docs.python.org/3/library/argparse.html) · [Python exclusive-create mode](https://docs.python.org/3/library/functions.html#open)

The command accepts up to 32 explicit regular input files. Raw envelopes and policies are capped at 512 KiB each using Devobs' existing document limit. Canonical interchange uses a 16 MiB combined file budget to accommodate round trips, with at most 10,000 records and diagnostics before cross-file deduplication and 100 required checks. The parser rejects duplicate JSON keys, malformed data and invalid encodings. Extra REST fields are dropped by projection and never included in output. Labels use a restricted ASCII form and reject known sensitive patterns. Review input labels for proprietary information before importing, since a shape check cannot recognize every sensitive identifier.

### Verified synthetic walk-through

These commands use only synthetic inputs. A reviewed example policy deliberately requires the fixture's failing Build job.

```sh
evidence_work="$(mktemp -d)"
python3 -m devobs.ci_evidence normalize tests/fixtures/ci_evidence/github-actions.json --output "$evidence_work/normalized.json"
cat > "$evidence_work/policy.json" <<'JSON'
{"schema_version":1,"required_checks":[{"source_kind":"github_actions","source_repository":"example/ci-demo","source_revision":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","source_run_id":101,"source_run_attempt":1,"execution_environment":"hosted:github_actions","component":"workflow_job","source_check_name":"Build","provenance":"synthetic"}]}
JSON
python3 -m devobs.ci_evidence summarize "$evidence_work/normalized.json" --policy "$evidence_work/policy.json"
python3 -m devobs.ci_evidence report "$evidence_work/normalized.json" --policy "$evidence_work/policy.json"
```

Observed JSON excerpt and Markdown summary from the fixture.

```json
{"evidence_record_count":3,"evidence_unit_counts":{"browser_observation":0,"workflow_job":3},"quality_assessment":"FAIL","result_counts":{"BLOCKED":0,"CANCELLED":0,"CONFLICT":0,"FAIL":1,"PASS":1,"PENDING":0,"SKIPPED":1,"UNKNOWN":0}}
```

```markdown
# CI evidence

## Summary

- Advisory assessment `FAIL`
- Canonical records 3
- Distinct executions 3
```

For production-adjacent troubleshooting, compare the requested revision, provenance, environment and attempt with the normalized scope first. If a report shows CONFLICT, retrieve independent observations for the exact execution and retain both variants. If assessment remains UNKNOWN, obtain a human-reviewed required-check policy. Rollback uses a reviewed revert of this PR. The offline command has no live resources or stored state to roll back.

## Verification and future interfaces

**VERIFIED:** Under Python 3.12.14, synthetic reports matched byte-for-byte with input ordering reversed and socket and subprocess activity denied. The timed operation normalized and aggregated unique GitHub job metadata in memory. Each timing is the median of three runs. Peak memory is traced Python allocations from a separate invocation, excluding the constructed input. These are local observations.

| Records | Median ms | Peak traced MiB |
| ---: | ---: | ---: |
| 100 | 9.53 | 0.27 |
| 1,000 | 106.55 | 2.31 |
| 10,000 | 1,102.97 | 23.50 |

Run `python3 -m unittest discover -s tests -p test_ci_evidence.py -v` for the focused offline contract and CLI verification. The new suite derives data from synthetic fixtures. GitHub run links and broader regression results belong in the draft PR. PostgreSQL, production tenants, live collection and browser execution are outside this engine's verification scope.

**UNVERIFIED future work:** A future advisory component may consume validated, sanitized reports and return evidence-linked explanations, confidence-qualified hypotheses, and requests for missing evidence. Deterministic outcomes and human review retain authority over all decisions. Each mission below requires its own branch, test plan, acceptance gate and review.

| Mission | Scope |
| --- | --- |
| 06 | Read-only collection through explicitly authorized repository interfaces |
| 07 | Central evidence history and quality trends |
| 08 | AI-assisted failure explanation from sanitized evidence |
| 09 | Human-reviewed engineering recommendations |
| 10 | Central Devobs quality intelligence dashboard |
| 11 | Controlled CineForge-AI integration |
| 12 | Release-readiness and rollback evidence reports |
