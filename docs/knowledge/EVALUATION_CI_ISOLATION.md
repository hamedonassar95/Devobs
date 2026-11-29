# KI evaluation CI separation

**Status:** current branch isolates sealed rows from routine CI, and the routine test inventory is fully classified. No held-out executor is configured; held-out access remains unavailable. This branch is not merged or production-ready.
**Current branch base:** `ad18d847c2d1893dc35e71cf7a9f463c2aafd4bc` (PR #800 merge)
**Preserved Knowledge Decision Gateway commit:** `5bcc4381f670952d57ef9a4ca7c4f2cc53aaaa82`
**Metric contract:** `devobs-rag-metrics-v2.0.0` (`PENDING_HUMAN_REVIEW`)
**Frozen dataset SHA-256:** `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9`
**Historical report SHA-256:** `a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6`

## Purpose and limits

Routine Python CI invokes `scripts/run_ki_test_suite.py --suite standard`
through the existing reusable Python job. The current pinned inventory has
**202 test files and 2,300 unittest cases**; all are assigned to the standard
suite because frozen-data-dependent test cases were converted to independent
synthetic fixtures. Both the sorted test-file list and test identifiers are
SHA-256 pinned. An added, removed, duplicated, malformed, or unclassified test
fails closed before execution until a reviewed inventory update is made.

Current inventory pins: test files
`de8fa159f230d8b8ceafdee9137dac00460c405ad5768e59f05fa094d1b9a733`;
test identifiers `863677b8d9f26e3e1074000af88acd483c25d641528ccc0c4ec6bbeb534cfd84`.
At `origin/main` (`ad18d847c2d1893dc35e71cf7a9f463c2aafd4bc`), the read-only
AST inventory had 198 test files and 2,247 declared test methods. The branch
inventory has 202 files and 2,300 methods; the difference includes the
preserved gateway and isolation work. The 46 tests formerly assigned to a
controlled suite remain present but now use synthetic fixtures for V1
behavior and routine development-only access for V2.

Routine CI may hash frozen V1/V2 corpus, query, and historical-report files as
raw bytes to verify fixed fingerprints. It does not deserialize those files.
The V2 development benchmark and Knowledge Decision Gateway decode only the
80 development queries and 120 development chunks. The loader verifies the
raw bundle hash and canonical row counts, selects canonical development lines
without passing other lines to a JSON decoder, and returns no raw sealed
records. Tests exercise this boundary with an opaque, deliberately invalid
synthetic sealed line and patched full-dataset parsers. V1 evaluator,
validator, and metric-contract behavior tests now use generated synthetic
fixtures rather than the frozen V1 records.

This holdout is **procedural, not confidential**: the repository is public, so
anyone can inspect the committed records outside routine CI. Hash verification
preserves evidence integrity; it cannot reverse prior exposure or establish
secrecy.

The CI matrix still uses its existing check names, required security job,
disposable PostgreSQL RLS job, site contract, local container/Trivy scan,
Terraform validation, and final validation job. The separate bounded
development-split smoke test uses only temporary synthetic records and the
existing retrieval engine. The older KI-3 evaluator suite remains a separate
synthetic fixture under `tests/fixtures/knowledge/retrieval-*`; it is not the
approved 128-query/192-chunk dataset or its held-out split.

## Test classification

| Test source | Routine CI | Sealed records decoded? | Reason |
| --- | --- | --- | --- |
| `tests/test_rag_evaluation_engine.py` | Yes | No | Metric and evaluator behavior uses generated synthetic V1 fixtures. |
| `tests/test_synthetic_evaluation.py` | Yes | No | Positive and negative validator cases use generated synthetic V1 fixtures. |
| `tests/test_rag_metric_contract.py` | Yes | No | Metrics use synthetic inputs; historical reports and frozen datasets are verified as bytes only. |
| `tests/test_independent_rag_dataset.py` | Yes | No | Dataset validation uses a synthetic V2 fixture; fingerprint assertions are byte-only. |
| `tests/test_independent_rag_v2_benchmark.py` | Yes | No | Benchmark tests use only development rows exposed by the guarded loader. |
| `tests/test_knowledge_decision_evaluation.py` | Yes | No | The evaluator loads and scores development records only. |
| `tests/test_ki_test_suite_isolation.py`, `tests/test_sealed_evaluation_isolation.py` | Yes | No | Approval, inventory, workflow, raw-byte integrity, opaque-line, and synthetic isolation tests. |

The runner uses the pinned full unittest inventory and fails if any class is
unclassified. Import-scope validation rejects unsafe data reads during test
module import. `compileall` checks syntax only; it does not execute tests or
decode evaluation records. The prior 46-test controlled classification is
historical; those test intents were retained with synthetic fixtures, and the
current inventory has zero controlled test cases.

## Workflow trigger audit

| Workflow | Trigger / effect relevant to this change |
| --- | --- |
| `.github/workflows/ci.yml` | Existing `push`, `pull_request`, `workflow_dispatch`, and `workflow_call` triggers remain. The Python job keeps its existing matrix/check name and now selects the standard suite. Push and PR runs use the branch revision. |
| `.github/workflows/reusable-python-ci.yml` | `workflow_call` only. Existing generic `unittest` and `pytest` modes remain; `ki-unittest` is an additional explicit mode used by the repository CI caller. |
| `.github/workflows/controlled-rag-evaluation.yml` | `workflow_dispatch` only. It requires the main branch and `confirm_heldout: true`, enters a named GitHub environment, and checks reviewer and branch restrictions. It has no schedule, push, pull-request, or workflow-run trigger. It was not dispatched. |
| `.github/workflows/one-click-deploy.yml` | Manual dispatch only; its existing main-only and explicit deploy confirmation remain required before it calls CI and production jobs. This task did not dispatch it. |
| `.github/workflows/incident-response.yml` | `workflow_run` for `CI` and `Deployment Health Check` on `main`, plus manual dispatch. Feature-branch push/PR runs do not match its `main` branch filter. Its main-branch failure response does not execute the RAG evaluator. |
| `.github/workflows/ai-provider-circuit-breaker.yml` | `workflow_run` only for the main-branch incident investigator, not for CI or the controlled RAG workflow. |
| `.github/workflows/ai-code-review.yml`, `.github/workflows/pr-agent.yml` | Pull-request review only. Neither runs the RAG test suite. Existing explicit budget/provenance/credential gates were preserved; no AI call was started by this task. |
| `.github/workflows/claude-code-assistant.yml` | Comment-triggered only; its existing budget variable gate must be true before the assistant can run. A feature push or opening this PR does not create a comment event. |
| `pull_request_target` triggers | None found in `.github/workflows/`. |
| GitHub App installation | **UNVERIFIED:** the read-only repository-installation metadata request returned HTTP 401. The visible automated PR reviewers are workflow jobs; no app review was started. |
| `.github/workflows/shellcheck.yml` | Push is restricted to `main`; PR checks require changes matching shell/workflow paths in that file. These changes do not match its PR path filters. |
| AgentDust workflows | Push triggers are restricted to their named test branches and path filters; this feature branch does not match. |
| Scheduled, repository-dispatch, and manually operated workflows | No trigger is caused by a feature-branch push or PR. No manual workflow was dispatched. |

The current `origin/main` still contains the old unrestricted Python unittest
command until this change is reviewed and merged. This branch does not push to
`main`; therefore its feature-branch push and PR checks use the revised standard
runner. No `skip-ci` directive or required-check bypass is used.

## Future independent evaluation approval boundary

The workflow requires all of the following before execution:

1. A manual `workflow_dispatch` on `main` with the explicit boolean
   `confirm_heldout: true` (default `false`).
2. A preflight job checks the environment metadata before any job references
   that environment. A missing environment or missing policy fails before it
   can be implicitly created by a job declaration.
3. GitHub's `rag-heldout-evaluation` environment gate approves the evaluation
   job before its steps start.
4. A second read-only metadata check after reviewer approval confirms at least
   one `required_reviewers` rule, `prevent_self_review: true`, and a
   `protected_branches: true` deployment policy.
5. Runtime checks require `GITHUB_ACTIONS=true`, the dispatch event,
   `refs/heads/main`, the explicit confirmation, and the verified reviewer-rule
   marker.
6. Any future executor must be bounded to 30 minutes with only `contents: read` and
   `deployments: read`; actions are SHA-pinned. No deployment, paid API, artifact
   publication, or automatic threshold activation occurs.

The current runner intentionally has no held-out test cases. Even after all
approval metadata passes, `scripts/run_ki_test_suite.py --suite heldout`
returns `heldout_executor_not_configured` before test inventory or evaluation
files are accessed. A future reviewer-approved change must introduce and audit
an isolated executor separately; this task does not authorize one.

**Current environment status: VERIFIED METADATA / execution BLOCKED.** On
2026-11-29, read-only GitHub metadata returned one required reviewer,
`prevent_self_review: false`, `custom_branch_policies: true`, and
`protected_branches: false`. The read-only deployment-branch-policy endpoint
returned exactly one rule, `main` of type `branch`, and no tag rules. The owner
reports that `main` protection and required checks are enabled, administrator
bypass is disabled, and the environment contains no secrets. The available
integration's branch-protection request returned HTTP 403, so the protection
claims remain **OWNER-REPORTED / NOT INDEPENDENTLY VERIFIED**. The environment
metadata response does not expose environment secrets; no secret endpoint was
read, so the no-secrets claim remains owner-reported.

The existing workflow intentionally requires both self-review prevention and
a protected-branches policy. The observed environment permits self-review and
uses a custom `main` allowlist, so the workflow will fail closed before loading
held-out tests. The sole owner is the configured reviewer and independent
review is still pending. No environment, branch protection, repository setting,
or workflow dispatch was changed.

The `ai-code-review.yml` and `pr-agent.yml` workflows require
`DEVOBS_AI_BUDGET_APPROVED == 'true'` before their inference actions. The owner
provided prior configuration evidence that this variable is `false`; it was
not independently re-read for this task because the repository-variable API
was unavailable to this integration. No AI review workflow was dispatched by
this task before the PR existed. Opening the Draft PR automatically triggered
AI Code Review run `46301081499`; its budget gate completed, while the secret
check, checkout and Codex review steps were skipped. Optional PR-Agent run
`46301081507` was skipped. No inference call was run. If the variable is
absent, these workflow conditions deny inference. A green CI run or future
controlled evaluation would not change the metric contract's
`PENDING_HUMAN_REVIEW` status or grant production authority.

The workflow contract follows GitHub's documentation for
[manual workflow dispatch](https://docs.github.com/en/actions/writing-workflows/choosing-when-your-workflow-runs/events-that-trigger-workflows#workflow_dispatch),
[deployment environments and protection rules](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments),
the [Get an environment REST endpoint](https://docs.github.com/en/rest/deployments/environments#get-an-environment),
and [GITHUB_TOKEN permissions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication#permissions-for-the-github_token).

## Current sealed-isolation verification (2026-11-29)

Current checks on `feature/rag-sealed-ci-isolation` are separate from the
historical results below. The exact V1/V2 byte fingerprints are verified by
the routine runner; no JSON parser is used for these frozen bytes.

| Check | Current result |
| --- | --- |
| `python3 -m unittest tests.test_rag_evaluation_engine tests.test_synthetic_evaluation tests.test_rag_metric_contract -v` | PASS: 75 tests |
| `python3 -m unittest tests.test_independent_rag_dataset tests.test_independent_rag_v2_benchmark tests.test_knowledge_decision_evaluation -v` | PASS: 65 tests (temporary path under `/dev/shm` due full `/tmp`) |
| `python3 -m unittest tests.test_sealed_evaluation_isolation tests.test_ki_test_suite_isolation -v` | PASS: 28 tests |
| `python3 -m unittest discover -s tests` (pinned CI environment, including Conftest 0.71.1 on `PATH`, temp files under `/dev/shm`) | PASS: 2,293 tests, 37 skipped |
| `python3 scripts/run_ki_test_suite.py --suite standard` (repository CI route) | PASS: 2,300 standard cases, 0 controlled cases, 37 skipped; all four V1/V2 dataset/report fingerprints match by raw bytes |
| `python3 -m compileall -q scripts tests` | PASS |
| `python3 scripts/check_agent_spec.py` | PASS |
| `python3 scripts/check_action_pins.py` | PASS: 49 workflow/template files |
| `python3 scripts/milestone_ledger.py --summary` | PASS; P01 and AI-9 remain BLOCKED, Codex runtime remains OPEN |
| `git diff --check` | PASS |
| Pinned actionlint via `scripts/lint_authored_workflows.py` | PASS: 39 authored workflow files |
| Gitleaks 8.24.3 current-tree scan (`--no-git --redact`) | PASS: zero findings |
| Bandit, existing CI scope | FAIL: one low-severity B101 `assert` in the preserved, unmodified Knowledge Decision Gateway source at `scripts/evaluate_knowledge_decision_gateway.py:839`; no suppression or gateway edit was made |
| pip-audit, `requirements-dev.lock` and `requirements-api.lock` | PASS: no known vulnerabilities in either lockfile |
| Push CI `46301047872`, exact head `7f1ae7a8b95fda9c3177187e183cdd8d563d76c8` | FAIL: Bandit reports the preserved Gateway B101 and Python 3.12/3.15 test jobs failed. Other matrix jobs passed. Available GitHub log access did not return the Python failure details, so their cause is UNVERIFIED. |
| PR CI `46301081608`, exact head `7f1ae7a8b95fda9c3177187e183cdd8d563d76c8` | FAIL: same security and Python test failures as push CI; other matrix jobs passed. Python failure cause is UNVERIFIED because logs were unavailable through the authorized read-only integration. |
| CodeQL check run `141466083573`, exact head `7f1ae7a8b95fda9c3177187e183cdd8d563d76c8` | PASS: no new alerts in code changed by this pull request. |

The full direct discovery run uses the pinned Python environment and checksum-
pinned Conftest from `/dev/shm/ki-pinned-tools`; its output is recorded in the
task report. A first run without that binary failed only the Terraform policy
fixture's pinned-tool precondition. No held-out workflow was dispatched. The
Bandit finding comes from the requested preserved Gateway commit, which is not
edited or suppressed in this task and remains a merge blocker until separately
reviewed.

The earlier saved-branch results below are retained as historical evidence,
not as the current task's verification results.

## Earlier implementation verification evidence (historical)

The following results describe the earlier saved implementation and are kept
as historical evidence, not as results for the current branch:

| Check | Result |
| --- | --- |
| `python -m unittest tests.test_ki_test_suite_isolation -v` | PASS: 19 tests |
| `python scripts/run_ki_test_suite.py --suite standard` | BLOCKED: two attempts exited 1 after 2,160 tests / 37 skips; first hit overlay `ENOSPC`, retry using `/dev/shm` hit a missing `conftest 0.71.1` tool and two temp-path fixture errors; 46 controlled tests were not executed |
| Frozen dataset and historical report integrity | PASS: exact byte hashes above; no JSON decoding by the integrity function |
| `python -m compileall -q scripts tests` | PASS |
| `python scripts/check_action_pins.py` | PASS: 49 workflow/template files |
| Authored workflow lint | PASS: actionlint 1.7.12 over 39 workflows |
| Gitleaks 8.24.3 current-tree scan | PASS: `detect --no-git --redact`; 0 findings. |
| Gitleaks event-range coverage helper | PASS: push-range simulation from base `8eacf9cda8ef91b37f6ede008838acb8e31e7e84` through the final local branch head; 4 commits scanned, 0 findings. This is local evidence, not hosted CI. |
| Bandit | PASS: no issues in the existing CI scan scope |
| `pip-audit` on `requirements-dev.lock` and `requirements-api.lock` | PASS: no known vulnerabilities found |
| YAML parse of the two changed workflows and the new controlled workflow | PASS |
| `git diff --check` | PASS |
| Hosted CI and CodeQL on this branch | NOT RUN: no push or PR was made |

These checks predate the current synthetic-fixture refactor and should not be
used to characterize its local results. Environment self-review and protected
branch metadata were previously observed to fail the workflow's safety policy;
no attempt is made here to change that setting or dispatch the workflow. No
held-out evaluator is configured.

## Local verification

```sh
python3 -m unittest tests.test_ki_test_suite_isolation -v
python3 scripts/run_ki_test_suite.py --suite standard
python3 scripts/check_action_pins.py
git diff --check
```

Do not run the controlled suite locally or dispatch its workflow as part of
routine verification. The `--suite heldout` mode requires a GitHub Actions
workflow dispatch on `main` and verified environment metadata, then fails
closed because no executor is configured. Existing Python CI dependency
installation remains through `requirements-api.lock` with hash verification;
this change introduces no package.

## Rollback

Revert this change in a reviewed PR. Keep the controlled workflow disabled from
dispatch until its environment protection is independently verified and a
separate held-out executor is reviewed. Routine `unittest discover -s tests`
remains enabled because the tests that previously deserialized frozen records
now use synthetic fixtures, while V2 tests consume development rows only. The
datasets, metric contract, historical reports, P01 gate, AI-9 gate, and Codex
runtime gate remain unchanged. This procedural holdout cannot undo public
access to the records.
