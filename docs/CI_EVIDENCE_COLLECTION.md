# On-demand CI evidence collection

## Verified architecture and authorization

PR #869 merged the Central CI Evidence Engine at `b481e8d2b0b171653b296a09f416836b16a06927`. The new command extends the existing Python `GitHubActionsClient.get_workflow_run()` and `get_jobs_for_run()` methods with bounded metadata options. It calls the same GitHub Actions adapter, validator, and report functions as the offline CLI. Existing incident-analysis callers retain their original methods and defaults. The browser and console status readers retain their own opt-in and cache behavior. [Merged evidence engine](https://github.com/hamedonassar95/Devobs/pull/869) · [Public collector](integrations/PORTFOLIO_PUBLIC_CI.md) · [Console status integration](https://github.com/hamedonassar95/Devobs/pull/777)

An operator must supply an enabled v1 local policy containing the exact repository and select a specific run. Eligible names are the intersection of the existing public portfolio targets and verified public console targets. The policy can narrow eligibility to `hamedonassar95/Devobs`, `hamedonassar95/ops`, or `hamedonassar95/devobs-saas`. The provider response must also identify the requested repository as public before the collector reads job pages. Missing, disabled, invalid, or overbroad policy fails before provider access. The collector never enumerates repositories.

The bounded provider path uses anonymous HTTPS GET requests to `api.github.com` and rejects redirects. It sends no credentials. It requests run metadata and jobs for the resolved attempt, projects only fields used by the collector and adapter, and keeps no persistent cache. GitHub can include extra REST fields in the wire response. The collector drops them before normalization and never requests log bodies, artifacts, or secrets. [Run metadata](https://docs.github.com/en/rest/actions/workflow-runs#get-a-workflow-run) · [Run attempt metadata](https://docs.github.com/en/rest/actions/workflow-runs#get-a-workflow-run-attempt) · [Attempt jobs](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt)

## Request, result, and limits

The [v1 collection schema](../schemas/ci-evidence-collection-v1.schema.json) defines the request and result. The request carries repository, run ID, optional attempt, explicit authorization policy, and optional required-check policy. The result separately records collection status, advisory assessment, observed attempt, revision, workflow name, job coverage, safe diagnostic codes, canonical observations and the engine report.

| Status | Interpretation |
| --- | --- |
| COMPLETE | All declared job IDs arrived, the run is completed, and the final run read agreed with the initial observation. Job conclusions remain independent of collection status. |
| PARTIAL | The run, page totals, job scope, or final consistency could not be fully established. Compatible earlier pages are preserved when canonical validation succeeds. |
| UNAVAILABLE | The provider did not yield usable job evidence because of a transport or availability error. |
| DENIED | The explicit policy, public-visibility check, or provider authorization denied access before usable job evidence was collected. |
| INVALID | The request or policy is malformed. |

Pages carry at most 20 jobs. The collector requests at most four pages and at most six provider calls, including the first and final run reads. It rejects any page that changes the expected total or carries a job with the wrong run, attempt or revision. Empty pages, duplicate-only pages, running workflows, pagination caps, and reruns remain visible as partial evidence. A malformed batch rejected by the existing engine contributes no canonical rows. Rate limits stop collection immediately, including the final recheck. [GitHub pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api) · [Rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)

The provider caps each response at 65,536 bytes and each request's socket timeout at five seconds. The collector checks a 20-second monotonic budget before and after each provider call. Response reads also check the per-request deadline between chunks. The budget stops additional calls and prevents late responses from completing a collection. OS DNS and socket behavior can delay return from an in-flight operation. [Python HTTPS connections and socket timeout](https://docs.python.org/3/library/http.client.html#http.client.HTTPSConnection)

Run and job status, conclusion and supplied job timing stay in the evidence layer. A run with pending jobs can return valid observations, and an open run remains partial. The result marks the origin as `provider_observed`, `synthetic`, or `not_observed`. Provider-observed rows use v1 canonical `user_supplied` provenance for schema compatibility. Their outer collection receipt preserves the additional source distinction. Source claims have no cryptographic attestation and the receipt supplies no implicit observation timestamp.

An explicit required-check policy uses the [existing engine contract](CI_EVIDENCE_ENGINE.md#reports-and-required-checks). Partial collection cannot return an advisory PASS. A known required failure remains FAIL. Missing required evidence is INCOMPLETE, and no supplied required checks yields UNKNOWN. Job counts describe jobs.

## Operator runbook

Create an explicit policy file for an already eligible repository. This example authorizes Devobs for the invocation.

```json
{"schema_version":1,"enabled":true,"repositories":["hamedonassar95/Devobs"]}
```

Run the existing module with the collection subcommand. Set `APPROVED_RUN_ID` to a run explicitly approved for collection.

```sh
python3 -m devobs.ci_evidence collect --repository hamedonassar95/Devobs \
  --run-id "$APPROVED_RUN_ID" --collection-policy collection-policy.json
```

Use `--attempt` to pin a reviewed attempt, otherwise the first response selects the attempt and the final read checks whether it changed. Use `--policy FILE` for required-check assessment, `--format markdown` for the human report, or `--output FILE` for exclusive file creation. The default output is JSON on stdout.

| Exit | Meaning |
| --- | --- |
| 0 | Complete collection, with any advisory quality outcome |
| 2 | Invalid arguments, request, JSON, or schema |
| 3 | An explicit local policy file could not be read |
| 4 | Output could not be written or the destination already exists |
| 5 | Collection denied |
| 6 | Provider unavailable |
| 7 | Partial collection |

For a denial, inspect local policy and existing public eligibility; the command does not request wider access. For partial coverage, compare the declared and retained job counts, inspect the diagnostic, and use the same reviewed attempt to reproduce. A rate limit, timeout, or invalid response remains visible rather than triggering additional requests. Rollback is a reviewed revert of the collector and tests. Existing offline reports, console status, and reusable workflows continue to use their original paths.

## Verification examples

**VERIFIED synthetic fixture.** `python3 -m unittest discover -s tests -p test_ci_evidence_collector.py -v` replays a completed synthetic run through the collector. The three canonical job results are PASS, FAIL, and SKIPPED. With no required-check policy, the result excerpt is:

```json
{"collection_status":"COMPLETE","completeness":{"collected_jobs":3,"expected_jobs":3,"pages_read":1},"observed_attempt":2,"quality_assessment":"UNKNOWN","provenance":{"authentication":"unverified","origin":"synthetic"}}
```

**BLOCKED live smoke.** The requested NOOR-AI candidate run `50896538486` belongs to a private repository outside the existing public policy. A local request for that exact repo and run exercises the deny path without a provider call. An authorized private metadata provider would require separate review and is outside this mission. [NOOR-AI candidate run](https://github.com/hamedonassar95/NOOR-AI/actions/runs/50896538486)

### Mission 06.1 public acceptance

**BLOCKED — Gate L.** GitHub confirms that `hamedonassar95/Devobs` is public. The existing public policy and an enabled one-repository local policy authorized this request. The selected [completed CI run](https://github.com/hamedonassar95/Devobs/actions/runs/50900126471) is run `50900126471`, attempt `1`, at `bc6b7d225b7c5ce1c0f9fc2ebd83ba9002cb54e8`. The acceptance command ran from collector revision `216f34e7bfc038fedffc95ddeb625f40394bd103`.

```sh
python3 -m devobs.ci_evidence collect --repository hamedonassar95/Devobs \
  --run-id 50900126471 --attempt 1 --collection-policy collection-policy.json
```

| Live receipt field | Observed value |
| --- | --- |
| Collection status and exit | `UNAVAILABLE`, exit `6` |
| Diagnostic | `provider_unavailable` |
| Observed source revision and attempt | Unavailable in the receipt |
| Provider activity | Initial run lookup attempted, zero job pages and zero job records |
| Job result distribution | Unavailable |
| Advisory quality assessment | `UNKNOWN` |
| Wall time | 5.172 seconds, including CLI startup |

The direct provider probe reported `ConnectionRefusedError` with errno 111 before it obtained metadata. A separate direct HTTPS probe also returned no HTTP response. This evidence establishes a transport blocker in the execution environment. The JSON receipt and its Markdown rendering both report the unavailable collection. An in-flight OS DNS or socket operation may delay return. The measured wall time describes this invocation and does not establish a strict end-to-end deadline.

**VERIFIED separately — public metadata import.** Read-only GitHub metadata for that exact run and attempt was supplied to the offline `normalize`, `summarize`, and `report` commands. All exited `0`. The canonical validator accepted 12 job records for the known revision, with 10 PASS and 2 SKIPPED. The `production-release` and `controlled-incident-drill` jobs remained SKIPPED. The offline report had no missing-job diagnostic. Its advisory assessment was UNKNOWN without a required-check policy and INCOMPLETE when that policy required `production-release`, with identical job coverage and result counts. These reports carry `user_supplied` provenance and establish offline normalization only. Provider-observed collection and its end-to-end normalization remain unverified.

**VERIFIED — authorization regression.** The NOOR-AI request for run `50896538486` continued to return DENIED with exit `5`, zero provider calls, and zero observations. The denial was checked with a provider that fails on any invocation and with socket and subprocess operations denied.

### Local measurements

**VERIFIED:** Python 3.12.14, seven synthetic completed collections per size. Times are medians. The provider only returned in-memory fixtures, and traced Python peak allocations come from a separate invocation. Network latency was outside this measurement.

| Jobs | Total ms | Normalization ms | Report ms | Provider calls | Peak traced KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | 3.11 | 1.37 | 1.48 | 3 | 75.2 |
| 40 | 6.00 | 2.65 | 2.93 | 4 | 137.4 |
| 80 | 6.88 | 3.05 | 3.46 | 6 | 248.6 |

The offline engine and collector suites passed together with socket and subprocess operations denied. The collector tests replace the network transport with fixtures. These results cover the class and CLI wiring under synthetic conditions.

## Future missions

Each future mission requires its own verification and human review.

| Mission | Scope |
| --- | --- |
| 07 | Versioned quality evidence history and trends |
| 08 | Evidence-grounded AI failure explanations |
| 09 | Human-reviewed engineering recommendations |
| 10 | Central Devobs intelligence dashboard |
| 11 | Explicitly authorized CineForge-AI integration |
| 12 | Release-readiness and rollback evidence reporting |
