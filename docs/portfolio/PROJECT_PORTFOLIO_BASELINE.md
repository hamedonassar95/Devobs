# Project portfolio baseline

**Snapshot:** 2026-12-13T19:31:12Z, with follow-up read-only GitHub reads on the same UTC date before this file was committed.
**Owner queried:** [hamedonassar95](https://github.com/hamedonassar95)
**Base used for this branch:** [Devobs `main` `a9e4129bbcc17559beeb1e3683d27ad070ebe752`](https://github.com/hamedonassar95/Devobs/commit/a9e4129bbcc17559beeb1e3683d27ad070ebe752)
**Scope:** Metadata inventory and reconciliation only. No integration was enabled, no workflow was dispatched, and no repository setting was changed.

This page does not replace [Automation Hub](../AUTOMATION_HUB.md), [STATE.md](../../STATE.md), or [the milestone ledger](../MILESTONE_LEDGER.md). A row here is not production acceptance.

## Status words

| Word | Meaning in this snapshot |
| --- | --- |
| VERIFIED | A linked GitHub response, local command, or file listing showed this fact. |
| VERIFIED_LIVE | A GitHub Actions run object in this snapshot completed with `conclusion=success` for the named workflow and SHA. That does not prove a hosted product, customer flow, or release gate. |
| CONFIGURED | A workflow file or hub sentence names the connection. Configuration is not a completed run. |
| UNVERIFIED | The available metadata does not prove the claim. Incomplete runs stay here. |
| BLOCKED | The offline ledger gate is still blocked, or a required check cannot proceed. A failed Actions conclusion is reported as that conclusion, not relabeled as a product outage. |
| NOT_CONNECTED | No usable repository or workflow link was visible to the authenticated owner. |
| OWNER_REVIEW_REQUIRED | The metadata is not enough to classify the repository. |

## How this was collected

Authenticated GitHub CLI read-only calls, as [hamedonassar95](https://github.com/hamedonassar95). No secret, environment value, Actions log, or customer record was read. Workflow inspection kept only `uses:` / `workflow_call` lines and did not copy environment or credential values.

| Evidence | API | Official reference |
| --- | --- | --- |
| Repositories owned by the authenticated user | `GET /user/repos?per_page=100&affiliation=owner` and `visibility=private` | [List repositories for the authenticated user](https://docs.github.com/en/rest/repos/repos#list-repositories-for-the-authenticated-user) |
| Fork parent, visibility, archive flag, default branch, `pushed_at` | `GET /repos/{owner}/{repo}` | [Get a repository](https://docs.github.com/en/rest/repos/repos#get-a-repository) |
| Default-branch tip | `GET /repos/{owner}/{repo}/commits/{default_branch}` | [Get a commit](https://docs.github.com/en/rest/commits/commits#get-a-commit) |
| Open pull requests and `draft` | `GET /repos/{owner}/{repo}/pulls?state=open&per_page=100` | [List pull requests](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests) |
| Open issue search count | `GET /search/issues` | [Search issues and pull requests](https://docs.github.com/en/rest/search/search#search-issues-and-pull-requests) |
| Workflow names | `GET /repos/{owner}/{repo}/actions/workflows?per_page=100` | [List repository workflows](https://docs.github.com/en/rest/actions/workflows#list-repository-workflows) |
| Latest runs | `GET /repos/{owner}/{repo}/actions/runs?per_page=5` | [List workflow runs for a repository](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository) |
| Root file names and selected workflow `uses:` lines | `GET /repos/{owner}/{repo}/contents/{path}` | [Get repository content](https://docs.github.com/en/rest/repos/contents#get-repository-content) |

`pushed_at` is the repository's last push on any ref. It is not the default-branch committer timestamp. Run lists are ordered by `created_at` descending. `open_issues_count` includes pull requests.

The owner list returned **21** repositories. A separate `visibility=private` request returned **0**. None of the 21 is archived. No organization membership was returned by `GET /user/orgs`.

## Offline ledger versus live GitHub

`python3 scripts/milestone_ledger.py --summary` reads the local ledger. It does not query GitHub. Exit code **0**. Exact stdout:

```json
{"gate_statuses": {"ai9-detection-quality": "BLOCKED", "codex-agent-runtime-acceptance": "OPEN", "p01-managed-saas": "BLOCKED"}, "latest_pr": 823, "merged_milestones": 351, "open_gates": 3, "repository": "hamedonassar95/Devobs"}
```

| Source | What it shows | Label |
| --- | --- | --- |
| Offline ledger summary | `latest_pr` 823, 351 merged milestones, AI-9 BLOCKED, P01 BLOCKED, Codex runtime OPEN | VERIFIED as local ledger output only |
| Ledger file | `pr_number` 823 is present. `824` is absent. | VERIFIED by search of [docs/MILESTONE_LEDGER.json](../MILESTONE_LEDGER.json) |
| Live pull request | [PR #824](https://github.com/hamedonassar95/Devobs/pull/824) is `MERGED`, not draft, into `main`, merge commit `a9e4129bbcc17559beeb1e3683d27ad070ebe752`, `mergedAt` `2026-12-01T02:33:24Z`, title `feat: prototype synthetic trusted authorization decisions` | VERIFIED live GitHub |
| [STATE.md](../../STATE.md) | The newest section records PR #823, not #824 | STALE relative to live `main` |
| [docs/DEVOBS_READINESS_CURRENT.md](../DEVOBS_READINESS_CURRENT.md) | No mention of #823 or #824. Its 2026-11-15 section still says the ledger contains 254 milestones | STALE relative to both the current ledger and live `main` |

The ledger gates above are recorded statuses. This snapshot did not re-test AI-9, P01, or Codex runtime. They are not marked complete.

## Owner repository inventory

Default-branch SHAs and committer dates are from the commit API. `pushed_at` is from the repository object.

| Repository | Visibility | Archived | Fork parent | Default branch | `pushed_at` | Default-branch SHA | Committer date | Class |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| [Devobs](https://github.com/hamedonassar95/Devobs) | public | no | — | `main` | 2026-12-11T20:28:51Z | [`a9e4129bbcc17559beeb1e3683d27ad070ebe752`](https://github.com/hamedonassar95/Devobs/commit/a9e4129bbcc17559beeb1e3683d27ad070ebe752) | 2026-12-01T02:33:23Z | Operational hub |
| [devobs-saas](https://github.com/hamedonassar95/devobs-saas) | public | no | — | `main` | 2026-11-20T00:23:51Z | [`a0889dce0785cbe96cd78233ecadbe4163df805a`](https://github.com/hamedonassar95/devobs-saas/commit/a0889dce0785cbe96cd78233ecadbe4163df805a) | 2026-11-20T00:23:50Z | Operational project |
| [ops](https://github.com/hamedonassar95/ops) | public | no | — | `main` | 2026-11-25T04:50:42Z | [`2d94d9406e6137d4320f2511e4e1d6842128dd5b`](https://github.com/hamedonassar95/ops/commit/2d94d9406e6137d4320f2511e4e1d6842128dd5b) | 2026-11-25T04:50:41Z | Operational project, separate from the hub table |
| [LiveOps-Integration](https://github.com/hamedonassar95/LiveOps-Integration) | public | no | — | `main` | 2026-11-20T00:24:37Z | [`d34c9b1fa2ed75081f0356f21e3fc404f3810a14`](https://github.com/hamedonassar95/LiveOps-Integration/commit/d34c9b1fa2ed75081f0356f21e3fc404f3810a14) | 2026-11-20T00:24:37Z | Operational project, not in the hub table |
| [al-dala-mobile](https://github.com/hamedonassar95/al-dala-mobile) | public | no | — | `main` | 2026-10-06T07:27:27Z | [`e64c7693e9cca2e7090db81b9982bdead228ce95`](https://github.com/hamedonassar95/al-dala-mobile/commit/e64c7693e9cca2e7090db81b9982bdead228ce95) | 2026-10-06T07:26:31Z | Thin operational site repo |
| [DevOps-Bash-tools](https://github.com/hamedonassar95/DevOps-Bash-tools) | public | no | [HariSekhon/DevOps-Bash-tools](https://github.com/HariSekhon/DevOps-Bash-tools) | `master` | 2026-12-11T02:06:27Z | [`af64c0cf5c625370f1eb220bd4e87f9445fff729`](https://github.com/hamedonassar95/DevOps-Bash-tools/commit/af64c0cf5c625370f1eb220bd4e87f9445fff729) | 2026-12-11T02:06:26Z | Shared-infrastructure fork |
| [unity-gateway](https://github.com/hamedonassar95/unity-gateway) | public | no | [databricks/unity-gateway](https://github.com/databricks/unity-gateway) | `main` | 2026-10-03T21:43:40Z | [`3108c95a11bf3938cdc4b7c54ae3e752c2d72582`](https://github.com/hamedonassar95/unity-gateway/commit/3108c95a11bf3938cdc4b7c54ae3e752c2d72582) | 2026-10-03T21:40:28Z | Experiment fork |
| [pyperformance](https://github.com/hamedonassar95/pyperformance) | public | no | [python/pyperformance](https://github.com/python/pyperformance) | `main` | 2026-11-11T22:54:03Z | [`286ace79124a337a64094b94b61511c96824472e`](https://github.com/hamedonassar95/pyperformance/commit/286ace79124a337a64094b94b61511c96824472e) | 2026-11-11T22:54:02Z | Fork, not a Devobs path |
| [server](https://github.com/hamedonassar95/server) | public | no | [nextcloud/server](https://github.com/nextcloud/server) | `master` | 2026-10-10T20:35:43Z | [`c4b2643a499c09bedfef665e3b5bf6afe9c02b13`](https://github.com/hamedonassar95/server/commit/c4b2643a499c09bedfef665e3b5bf6afe9c02b13) | 2026-10-10T07:59:27Z | Fork, not a Devobs path |
| [remix-project](https://github.com/hamedonassar95/remix-project) | public | no | [remix-project-org/remix-project](https://github.com/remix-project-org/remix-project) | `master` | 2026-10-10T05:41:22Z | [`f279f1d8bca272aa798f5d611be8be532d228023`](https://github.com/hamedonassar95/remix-project/commit/f279f1d8bca272aa798f5d611be8be532d228023) | 2026-10-10T05:41:22Z | Fork |
| [edwards25519](https://github.com/hamedonassar95/edwards25519) | public | no | [FiloSottile/edwards25519](https://github.com/FiloSottile/edwards25519) | `main` | 2026-02-17T19:01:47Z | [`b182a6575cfd9f4fbb1d1d4e487a6b00a3ec06f7`](https://github.com/hamedonassar95/edwards25519/commit/b182a6575cfd9f4fbb1d1d4e487a6b00a3ec06f7) | 2026-02-17T17:23:26Z | Fork |
| [browser-compat-data](https://github.com/hamedonassar95/browser-compat-data) | public | no | [mdn/browser-compat-data](https://github.com/mdn/browser-compat-data) | `main` | 2023-01-22T00:59:30Z | [`7331da14a5a03cfee6bc9ae1fcd5b32a4001348f`](https://github.com/hamedonassar95/browser-compat-data/commit/7331da14a5a03cfee6bc9ae1fcd5b32a4001348f) | 2023-01-22T00:59:30Z | Fork |
| [sentry-docs](https://github.com/hamedonassar95/sentry-docs) | public | no | [getsentry/sentry-docs](https://github.com/getsentry/sentry-docs) | `master` | 2022-06-08T14:56:45Z | [`166173453364346b169f97bc232f3466d68eef20`](https://github.com/hamedonassar95/sentry-docs/commit/166173453364346b169f97bc232f3466d68eef20) | 2022-06-08T13:29:44Z | Fork |
| [opensource.guide](https://github.com/hamedonassar95/opensource.guide) | public | no | [github/opensource.guide](https://github.com/github/opensource.guide) | `main` | 2022-06-20T16:00:34Z | [`8fe3516b1a9732dc7364eb1bc609e31e5412ef72`](https://github.com/hamedonassar95/opensource.guide/commit/8fe3516b1a9732dc7364eb1bc609e31e5412ef72) | 2022-06-13T12:29:42Z | Educational fork |
| [Spoon-Knife](https://github.com/hamedonassar95/Spoon-Knife) | public | no | [octocat/Spoon-Knife](https://github.com/octocat/Spoon-Knife) | `main` | 2024-08-21T15:25:42Z | [`d0dd1f61b33d64e29d8bc1372a94ef6a2fee76a9`](https://github.com/hamedonassar95/Spoon-Knife/commit/d0dd1f61b33d64e29d8bc1372a94ef6a2fee76a9) | 2014-02-12T23:20:44Z | Educational fork |
| [skills-introduction-to-github](https://github.com/hamedonassar95/skills-introduction-to-github) | public | no | — | `main` | 2026-10-09T22:36:36Z | [`ddfa859036807dcb09553ba9f2aacc3a173c2508`](https://github.com/hamedonassar95/skills-introduction-to-github/commit/ddfa859036807dcb09553ba9f2aacc3a173c2508) | 2026-10-09T22:36:35Z | Educational |
| [skills-introduction-to-gith](https://github.com/hamedonassar95/skills-introduction-to-gith) | public | no | — | `main` | 2026-10-09T22:40:19Z | [`1642c644561fef191a4ed84b9e82d054828f4c38`](https://github.com/hamedonassar95/skills-introduction-to-gith/commit/1642c644561fef191a4ed84b9e82d054828f4c38) | 2026-10-09T22:40:19Z | Educational duplicate |
| [Next.js](https://github.com/hamedonassar95/Next.js) | public | no | — | `main` | 2023-01-20T22:37:43Z | [`3f11f046abf8d3789dd3288cd0f19864c00c8bf4`](https://github.com/hamedonassar95/Next.js/commit/3f11f046abf8d3789dd3288cd0f19864c00c8bf4) | 2023-01-20T22:37:43Z | Educational template |
| [hamedonassar95](https://github.com/hamedonassar95/hamedonassar95) | public | no | — | `main` | 2022-12-29T04:04:09Z | [`0fba765128358959b1d1385c8ad1df56a81e5c9f`](https://github.com/hamedonassar95/hamedonassar95/commit/0fba765128358959b1d1385c8ad1df56a81e5c9f) | 2022-12-29T04:04:09Z | Profile repository |
| [mohammadnassar](https://github.com/hamedonassar95/mohammadnassar) | public | no | — | `main` | 2026-10-04T04:28:35Z | [`9dc54b3512d03239c08416b96d90c579a0fc0a08`](https://github.com/hamedonassar95/mohammadnassar/commit/9dc54b3512d03239c08416b96d90c579a0fc0a08) | 2026-10-04T04:28:35Z | OWNER_REVIEW_REQUIRED |
| [m.n](https://github.com/hamedonassar95/m.n) | public | no | — | API says `main` | 2022-05-28T21:36:07Z | none | — | OWNER_REVIEW_REQUIRED |

`m.n` is an empty Git repository. The commit API returned HTTP 409 `Git Repository is empty.` The contents API returned HTTP 404 `This repository is empty.` The repository object still reports `default_branch=main`.

`mohammadnassar` has no description. Its root listing contains only `.github`. The workflows API lists one active workflow, `Summarize new issues`, and the runs call returned no runs. It is not classified as operational.

`skills-introduction-to-gith` is a second GitHub Skills exercise with a truncated name. It is educational, not a second product. Both skills repositories expose Step 0–4 workflows and one successful Step 0 run on their default branch. They are not automation consumers.

Devobs `pushed_at` is 2026-12-11 because later refs were pushed. The default-branch commit itself is 2026-12-01.

## Names in older docs that are not owned here

Direct `GET /repos/hamedonassar95/{name}` returned HTTP 404, and none of these names is in the 21-repository owner list. A 404 does not by itself prove deletion versus transfer or rename. Combined with the owner list and zero private repositories, these names are not currently owned by this account. Historical statements that they were private and readable are not current evidence.

| Name probed | HTTP | Previous documentation |
| --- | --- | --- |
| `phone-repair-assistant-v2` | 404 | [Automation Hub](../AUTOMATION_HUB.md) and [portfolio v1](PORTFOLIO_V1_READINESS.md) |
| `DevObs-ai-Intelligence-` | 404 | Same two documents |
| `DevObs-ai-Intelligence` | 404 | Alternate spelling, also absent |
| `CineForge-AI` and `cineforge` | 404 | Mentioned only as a review handoff, not as an owned repo in the hub table |
| `Levelvz` and `levelvz` | 404 | Not in the hub table |

Status for all six names: **NOT_CONNECTED**.

## Devobs operational metadata

Repository: public, not archived, not a fork, default branch `main`, tip `a9e4129bbcc17559beeb1e3683d27ad070ebe752`.
`open_issues_count` was **46**. The pulls API returned **14** open pull requests. Issue search returned **32** open issues and **14** open PRs. 32 + 14 = 46. Search counts can lag the primary API; here they match.

### Open pull requests

All 14 are open, not draft, and authored by `dependabot[bot]` with a `dependencies` label. There is no open feature pull request in this set. None was approved, merged, or closed by this work.

| PR | Title | Labels |
| --- | --- | --- |
| [#839](https://github.com/hamedonassar95/Devobs/pull/839) | build(deps-dev): bump cross-spawn from 7.0.6 to 7.1.2 in /tests/firebase-emulator in the npm_and_yarn group across 1 directory | dependencies, javascript |
| [#838](https://github.com/hamedonassar95/Devobs/pull/838) | build(deps): bump websocket-driver from 0.7.5 to 0.8.3 in /apps/ai-intelligence-console in the npm_and_yarn group across 1 directory | dependencies, javascript |
| [#837](https://github.com/hamedonassar95/Devobs/pull/837) | build(deps): bump @vitejs/plugin-react from 6.3.0 to 6.3.1 in /apps/ai-intelligence-console | dependencies, javascript |
| [#836](https://github.com/hamedonassar95/Devobs/pull/836) | build(deps): bump @google/genai from 3.6.1 to 3.7.0 in /apps/ai-intelligence-console | dependencies, javascript |
| [#835](https://github.com/hamedonassar95/Devobs/pull/835) | build(deps-dev): bump autoprefixer from 10.7.0 to 10.7.1 in /apps/ai-intelligence-console | dependencies, javascript |
| [#834](https://github.com/hamedonassar95/Devobs/pull/834) | build(deps): bump vite from 8.4.0 to 8.4.1 in /apps/ai-intelligence-console | dependencies, javascript |
| [#833](https://github.com/hamedonassar95/Devobs/pull/833) | build(deps): bump lucide-react from 1.82.0 to 1.87.0 in /apps/ai-intelligence-console | dependencies, javascript |
| [#832](https://github.com/hamedonassar95/Devobs/pull/832) | build(deps): bump opentelemetry-sdk from 1.45.2 to 1.45.3 | dependencies, python, python-3.15 |
| [#831](https://github.com/hamedonassar95/Devobs/pull/831) | build(deps): bump opentelemetry-exporter-otlp-proto-http from 1.45.2 to 1.45.3 | dependencies, python, python-3.15 |
| [#830](https://github.com/hamedonassar95/Devobs/pull/830) | build(deps): bump cryptography from 50.0.2 to 51.0.1 | dependencies, python, python-3.15 |
| [#829](https://github.com/hamedonassar95/Devobs/pull/829) | build(deps): bump actions/setup-node from 7.1.0 to 7.2.0 | dependencies, github_actions, ci-security |
| [#828](https://github.com/hamedonassar95/Devobs/pull/828) | build(deps): bump aws-actions/configure-aws-credentials from 6.3.1 to 6.3.2 | dependencies, github_actions, ci-security |
| [#827](https://github.com/hamedonassar95/Devobs/pull/827) | build(deps): bump anthropics/claude-code-action from 1.0.290 to 1.0.294 | dependencies, github_actions, ci-security |
| [#826](https://github.com/hamedonassar95/Devobs/pull/826) | build(deps): bump github/gh-aw-actions/setup from 1.4.0 to 1.4.6 | dependencies, github_actions, ci-security |

### Latest five repository runs

Unfiltered `actions/runs?per_page=5`. These are not the latest application CI on `main`.

| Conclusion | Status | Workflow | Branch | Head SHA | Created | URL |
| --- | --- | --- | --- | --- | --- | --- |
| success | completed | Dependabot npm_and_yarn group Update #1781812821 (`tests/firebase-emulator`) | `main` | `a9e4129bbcc17559beeb1e3683d27ad070ebe752` | 2026-12-11T23:09:26Z | [48895393638](https://github.com/hamedonassar95/Devobs/actions/runs/48895393638) |
| success | completed | Dependabot npm_and_yarn group Update #1781812819 (`apps/ai-intelligence-console`) | `main` | `a9e4129bbcc17559beeb1e3683d27ad070ebe752` | 2026-12-11T23:09:26Z | [48895393557](https://github.com/hamedonassar95/Devobs/actions/runs/48895393557) |
| success | completed | Dependabot npm_and_yarn group Update #1781754537 (`tests/firebase-emulator`) | `main` | `a9e4129bbcc17559beeb1e3683d27ad070ebe752` | 2026-12-11T22:38:19Z | [48890830991](https://github.com/hamedonassar95/Devobs/actions/runs/48890830991) |
| success | completed | Dependabot npm_and_yarn group Update #1781754535 (`apps/ai-intelligence-console`) | `main` | `a9e4129bbcc17559beeb1e3683d27ad070ebe752` | 2026-12-11T22:38:19Z | [48890830933](https://github.com/hamedonassar95/Devobs/actions/runs/48890830933) |
| failure | completed | CI | `ci/release-drafter` | `97119e467033fcfdfa3c07773c815d70e57c58cd` | 2026-12-11T20:28:54Z | [48869231510](https://github.com/hamedonassar95/Devobs/actions/runs/48869231510) |

The failed run is not a `main` run. Logs were not read, so its cause is **UNVERIFIED**.

### Additional default-branch CI query

This is not a substitute for the five-run window. `GET .../actions/workflows/ci.yml/runs?branch=main&per_page=3`:

| Conclusion | Attempt | Event | SHA | Created | URL |
| --- | --- | --- | --- | --- | --- |
| success | 3 | push | `a9e4129bbcc17559beeb1e3683d27ad070ebe752` | 2026-12-01T02:33:27Z | [46561969132](https://github.com/hamedonassar95/Devobs/actions/runs/46561969132) |
| success | 1 | push | `a6d90095b19fbcfc9429d86b721acc8a79f5fec2` | 2026-12-01T01:58:19Z | [46557486892](https://github.com/hamedonassar95/Devobs/actions/runs/46557486892) |
| success | 1 | push | `2011937fa0314f263cd7747bf15de206388760a4` | 2026-12-01T01:27:37Z | [46553492999](https://github.com/hamedonassar95/Devobs/actions/runs/46553492999) |

The current `main` CI workflow run is **VERIFIED_LIVE** for that workflow object only. Attempt 3 means the run was retried. Jobs were not re-listed. Pages, health checks, CodeQL, and release gates were not re-checked in this task.

### Workflow names

The workflows API returned `total_count` 63 and 63 entries, all `state=active`. Two files share the display name `Compile Agentic Workflow`, and CodeQL appears both as `.github/workflows/codeql.yml` and as dynamic code scanning.

| Path | Name |
| --- | --- |
| `.github/workflows/agentdust-compatibility.yml` | AgentDust Compatibility Check |
| `.github/workflows/agentdust-doctor-sandbox.yml` | AgentDust Doctor Sandbox |
| `.github/workflows/agentdust-sigstore-verify.yml` | AgentDust Sigstore Verification |
| `.github/workflows/ai-code-review.yml` | AI Code Review |
| `.github/workflows/ai-provider-circuit-breaker.yml` | AI Provider Circuit Breaker |
| `.github/workflows/ai-provider-preflight.yml` | AI Provider Preflight |
| `.github/workflows/aws.yml` | Deploy to Amazon ECS |
| `.github/workflows/check-copilot-auth.yml` | Check Copilot Authentication |
| `.github/workflows/ci.yml` | CI |
| `.github/workflows/claude-code-assistant.yml` | Claude Code Assistant |
| `.github/workflows/codeql.yml` | CodeQL |
| `.github/workflows/compile-agentic-transport.yml` | Transport Compiled Agentic Lock |
| `.github/workflows/compile-agentic-workflow.yml` | Compile Agentic Workflow |
| `.github/workflows/compile-agentic.yml` | Compile Agentic Workflow |
| `.github/workflows/compile-phase7-auto.yml` | Compile Phase 7 Auto Model |
| `.github/workflows/compile-phase7-bot.yml` | Compile Phase 7 Bot Allowlist |
| `.github/workflows/compile-phase7-gpt41.yml` | Compile Phase 7 GPT 4.1 |
| `.github/workflows/compile-phase7-model.yml` | Compile Phase 7 Model Compatibility |
| `.github/workflows/compile-phase7-sonnet46.yml` | Compile Phase 7 Sonnet 4.6 |
| `.github/workflows/copilot-inference-smoke.yml` | Copilot inference smoke (manual) |
| `.github/workflows/deploy-pages.yml` | Deploy Pages |
| `.github/workflows/deployment-health-check.yml` | Deployment Health Check |
| `.github/workflows/devobs-staging-smoke.yml` | DevObs Staging Contract Smoke (manual read-only) |
| `.github/workflows/efficiency-improver.lock.yml` | Devobs Efficiency Improver — bounded pilot |
| `.github/workflows/facebook-post.yml` | Publish Facebook Page post |
| `.github/workflows/gitlab-mr-policy-audit-manual.yml` | GitLab MR Policy Audit (Read-only) |
| `.github/workflows/gitlab-replica-preflight-manual.yml` | GitLab Replica Read-only Preflight |
| `.github/workflows/incident-investigator-claude.lock.yml` | Devobs Incident Investigator — Claude Sonnet fallback |
| `.github/workflows/incident-investigator-vertex.lock.yml` | Devobs Incident Investigator — Vertex AI fallback |
| `.github/workflows/incident-investigator.lock.yml` | Devobs Incident Investigator |
| `.github/workflows/incident-response.yml` | Incident Response |
| `.github/workflows/one-click-deploy.yml` | One-click deploy |
| `.github/workflows/openssf-scorecard.yml` | OpenSSF Scorecard report |
| `.github/workflows/p01-evidence-gate.yml` | P01 Evidence Gate (manual, advisory) |
| `.github/workflows/phase8-contract-live-gate.yml` | Phase 8 Contract Live Gate |
| `.github/workflows/phase8-live-policy.yml` | Phase 8 Live Policy Evaluation |
| `.github/workflows/phase8-readonly-evidence.yml` | Phase 8 Read-Only Evidence |
| `.github/workflows/phase8b-ai-patch-generator.lock.yml` | Devobs Copilot Recovery Patch Preparer |
| `.github/workflows/phase8b-patch-publisher.yml` | Phase 8B Isolated Patch Publisher |
| `.github/workflows/portfolio-ai7-manual.yml` | Portfolio AI-7 Public CI Observation |
| `.github/workflows/pr-agent.yml` | Optional PR-Agent review |
| `.github/workflows/repository-dispatch.yml` | Repository Dispatch: Devobs AI Intelligence CI |
| `.github/workflows/repository-policy-audit.yml` | Repository policy audit |
| `.github/workflows/reusable-bash-ci.yml` | Reusable Bash CI |
| `.github/workflows/reusable-node-ci.yml` | Reusable Node.js CI |
| `.github/workflows/reusable-openssf-scorecard.yml` | Reusable OpenSSF Scorecard report |
| `.github/workflows/reusable-php-ci.yml` | Reusable PHP CI |
| `.github/workflows/reusable-python-ci.yml` | Reusable Python CI |
| `.github/workflows/rollback-pages.yml` | Rollback Pages |
| `.github/workflows/rollback-quality-check.yml` | Rollback target quality check |
| `.github/workflows/shellcheck.yml` | ShellCheck |
| `.github/workflows/trigger-clean-acceptance.yml` | Trigger Clean Phase 7 Acceptance Incident |
| `.github/workflows/trigger-controlled-incident.yml` | Trigger Controlled Incident |
| `.github/workflows/trigger-final-incident.yml` | Trigger Final Controlled Incident |
| `.github/workflows/trigger-phase7-retest.yml` | Trigger Phase 7 Investigator Retest |
| `.github/workflows/vercel-stage-test.yml` | Vercel staging test |
| `.github/workflows/verify-copilot-auth.yml` | Verify Copilot Authentication |
| `.github/workflows/zizmor-report.yml` | Zizmor workflow security report |
| `dynamic/agents/github-advanced-security` | GitHub Advanced Security |
| `dynamic/dependabot/dependabot-updates` | Dependabot Updates |
| `dynamic/dependabot/update-graph` | Dependency Graph |
| `dynamic/github-code-scanning/codeql` | CodeQL |
| `dynamic/pages/pages-build-deployment` | pages-build-deployment |

File presence is **CONFIGURED**. Aside from the `ci.yml` runs above and the Dependabot dynamic runs, these workflows were not executed and their latest conclusions were not collected. Manual, paid, deploy, and incident workflows stay unrun.

## Other relevant repositories

### devobs-saas

Workflows, all active: `CI` (`.github/workflows/ci.yml`), `Deploy to Google Cloud Run` (`deploy-gcp.yml`), `Recover failed preflight migration` (`recover-preflight-migration.yml`).

`ci.yml` contains `uses: hamedonassar95/Devobs/.github/workflows/reusable-node-ci.yml@6fae8aa9bd438f5c5e3d4122e953ffe90982b792`. That commit exists: [6fae8aa9bd438f5c5e3d4122e953ffe90982b792](https://github.com/hamedonassar95/Devobs/commit/6fae8aa9bd438f5c5e3d4122e953ffe90982b792), committer date 2026-10-20T15:50:49Z. The pin matches the hub sentence. That is **CONFIGURED**, not a completed call.

Open PR: [#35](https://github.com/hamedonassar95/devobs-saas/pull/35), not draft, author `hamedonassar95`, no labels, title `ci(security): gate Devobs SaaS on Trivy Docker image scans`. This is feature/CI work, not a dependency update. It was not approved.

Latest five runs:

| Conclusion | Status | Name | Branch | SHA | Created | URL |
| --- | --- | --- | --- | --- | --- | --- |
| null | pending | CI | `main` | `a0889dce0785cbe96cd78233ecadbe4163df805a` | 2026-11-20T00:23:54Z | [44645532444](https://github.com/hamedonassar95/devobs-saas/actions/runs/44645532444) |
| success | completed | CI | `feature/graphify-multi-repo` | `6e421a5ab59e07ca8eefee8a16845b12f7282b45` | 2026-11-20T00:16:43Z | [44644558599](https://github.com/hamedonassar95/devobs-saas/actions/runs/44644558599) |
| failure | completed | CI | `feature/docker-image-security-scan` | `dfda0a10c10c26f1d5b1c246fc3e2818c907d7b2` | 2026-11-19T19:10:49Z | [44595613803](https://github.com/hamedonassar95/devobs-saas/actions/runs/44595613803) |
| null | waiting | CI | `main` | `88d682907c0312d412adc534d65859fb09a3cf0a` | 2026-11-09T23:09:43Z | [42718150422](https://github.com/hamedonassar95/devobs-saas/actions/runs/42718150422) |
| success | completed | CI | `feature/incident-history-pagination` | `e40855ba8dc86aed39ed48399ea6365fa50ed5ce` | 2026-11-06T21:34:26Z | [42297840195](https://github.com/hamedonassar95/devobs-saas/actions/runs/42297840195) |

The current default-branch run was re-read: `status=pending`, `conclusion=null`, `updated_at=2026-11-20T00:27:39Z`. The older main run [42718150422](https://github.com/hamedonassar95/devobs-saas/actions/runs/42718150422) is `status=waiting`, `conclusion=null`, `updated_at=2026-11-14T00:37:50Z`. Neither is **VERIFIED_LIVE**. Feature-branch successes are not default-branch evidence. Job logs were not read.

### ops

Not a fork. Workflows: `Devobs AI Intelligence CI` (`ci.yml`), `CD Automated Deployment & Cloud Delivery` (`deploy.yml`), `Dispatch successful build to Devobs` (`dispatch-to-devobs.yml`).

`ci.yml` does not call a Devobs reusable workflow. `dispatch-to-devobs.yml` posts to `https://api.github.com/repos/hamedonassar95/Devobs/dispatches`. That line is **CONFIGURED**. No open pull requests.

Latest five runs:

| Conclusion | Status | Name | Branch | SHA | Created | URL |
| --- | --- | --- | --- | --- | --- | --- |
| skipped | completed | Dispatch successful build to Devobs | `main` | `2d94d9406e6137d4320f2511e4e1d6842128dd5b` | 2026-11-25T04:51:03Z | [45549561845](https://github.com/hamedonassar95/ops/actions/runs/45549561845) |
| failure | completed | Devobs AI Intelligence CI | `main` | `2d94d9406e6137d4320f2511e4e1d6842128dd5b` | 2026-11-25T04:50:45Z | [45549529817](https://github.com/hamedonassar95/ops/actions/runs/45549529817) |
| failure | completed | Dispatch successful build to Devobs | `main` | `d0f80f9e8256d01fc18cc1d117773df3fa76c2ae` | 2026-11-24T10:50:37Z | [45378593746](https://github.com/hamedonassar95/ops/actions/runs/45378593746) |
| success | completed | Devobs AI Intelligence CI | `main` | `d0f80f9e8256d01fc18cc1d117773df3fa76c2ae` | 2026-11-24T10:50:11Z | [45378521215](https://github.com/hamedonassar95/ops/actions/runs/45378521215) |
| success | completed | Devobs AI Intelligence CI | `feature/repair-bun-lockfile-consistency` | `2e60ba8b5cb4401e2d2280c74d0a9219d5d4bfae` | 2026-11-24T10:43:54Z | [45377542854](https://github.com/hamedonassar95/ops/actions/runs/45377542854) |

Current `main` CI concluded `failure`. Current dispatch concluded `skipped`. The dispatch path is not **VERIFIED_LIVE**. The [2026-11-24 ops review](../architecture/OPS_DEVOBS_INTEGRATION_REVIEW_2026-11-24.md) is historically useful and is stale at SHA `d0f80f9e8256d01fc18cc1d117773df3fa76c2ae`; live `main` is `2d94d9406e6137d4320f2511e4e1d6842128dd5b`.

### LiveOps-Integration

One active workflow, `LiveOps CI` (`.github/workflows/ci.yml`). Its `uses:` lines are `actions/checkout` and `oven-sh/setup-bun` only. No Devobs reusable workflow. No open pull requests. Latest run on current `main` succeeded: [44645637708](https://github.com/hamedonassar95/LiveOps-Integration/actions/runs/44645637708), `conclusion=success`, SHA `d34c9b1fa2ed75081f0356f21e3fc404f3810a14`, created 2026-11-20T00:24:40Z. That run is **VERIFIED_LIVE** for LiveOps CI only. It does not prove Gemini, Firebase, or a Devobs receiver.

The Devobs README describes an optional LiveOps CI bridge that records run metadata and does not enable inference. This snapshot did not observe a live delivery. Bridge status: documented locally, live path **UNVERIFIED**. Workflow link to Devobs: **NOT_CONNECTED**.

### al-dala-mobile

Root listing: `README.md` only (184 bytes). The contents were not opened. Workflow total is 0. Open pull requests: 0. The hub statement that the root is only a README remains **VERIFIED**. No independent deploy workflow was found. Automation status: **NOT_CONNECTED**. A Devobs Pages file is not evidence that this repository is deployed.

### DevOps-Bash-tools

Fork of HariSekhon/DevOps-Bash-tools. Default branch is `master`, not `main`. The hub URL `.../blob/main/.github/workflows/shellcheck.yaml` returns HTTP 404 `No commit found for the ref main`. The file exists on the default branch and contains `uses: hamedonassar95/Devobs/.github/workflows/reusable-bash-ci.yml@64e74ec031b8ffda3bb4ec04766482382b0a17ff`. That Devobs commit exists: [64e74ec031b8ffda3bb4ec04766482382b0a17ff](https://github.com/hamedonassar95/Devobs/commit/64e74ec031b8ffda3bb4ec04766482382b0a17ff), committer date 2026-10-16T23:13:47Z. Pin status: **CONFIGURED**. Hub branch in that URL: **STALE**.

Other inspected workflow files call `HariSekhon/GitHub-Actions` rather than Devobs. No open pull requests.

Latest five repository runs were Fork Sync `success` on `master` at `af64c0cf5c625370f1eb220bd4e87f9445fff729` ([49061338270](https://github.com/hamedonassar95/DevOps-Bash-tools/actions/runs/49061338270), 2026-12-13T03:24:18Z) and four `skipped` OS workflows. Those runs do not prove the Devobs Bash unit ran.

Latest ShellCheck workflow runs:

| Conclusion | Event | Branch | SHA | Created | URL |
| --- | --- | --- | --- | --- | --- |
| action_required | pull_request | `master` | `5eaa5aea5331d157fbc84bd92a8799dde63b31c9` | 2026-11-16T19:58:21Z | [43944874252](https://github.com/hamedonassar95/DevOps-Bash-tools/actions/runs/43944874252) |
| failure | pull_request | `master` | `5162693b0bba9ea7a09adcc49197af4716a354aa` | 2026-11-09T20:22:01Z | [42692270201](https://github.com/hamedonassar95/DevOps-Bash-tools/actions/runs/42692270201) |
| failure | push | `master` | `cc4f6390e7c54bebca186de95a82ee0434f8bbc1` | 2026-10-24T20:14:41Z | [40128902190](https://github.com/hamedonassar95/DevOps-Bash-tools/actions/runs/40128902190) |

Reusable Bash CI is not **VERIFIED_LIVE**. `action_required` is the run conclusion only; logs were not read and the run was not approved.

Active workflow names (38): Alpine, Alpine 3, Checkov, CodeOwners, Debian, Debian 10, Debian 11, Debian 12, Docker Build (Alpine), Docker Build (CentOS), Docker Build (Debian), Docker Build (Fedora), Docker Build (Ubuntu), Fedora, Fork Sync, Fork Update PR, Grype, JSON, Kics, Mac, Mac 11, Mac 12, Markdown, Python 3.10, Python 3.11, Semgrep Cloud, Semgrep, ShellCheck, SonarCloud, Trivy, Trivy Docker Image Scan, Ubuntu, Ubuntu 20.04, Ubuntu 22.04, GitHub Actions Ubuntu, Validation, XML, YAML.

### unity-gateway

Fork of databricks/unity-gateway. Workflow total 0. Open pull requests 0. The hub already says this fork is an experiment and is not part of the current Devobs deploy. That classification still matches the metadata. Devobs connection: **NOT_CONNECTED**.

## Automation Hub reconciliation

Historical sentences in the hub are left in place. This table says whether they are still true.

| Hub item | Live result | Status |
| --- | --- | --- |
| Devobs is the automation index and has its own CI | Repository, 63 workflows, and a successful `ci.yml` run on the current `main` SHA exist | Repository VERIFIED. That CI run VERIFIED_LIVE. Hosted API, P01, and AI-9 not re-proven |
| DevObs AI Intelligence receiver and metadata sender | Repository name is not owned; GET 404 | NOT_CONNECTED |
| devobs-saas calls Node CI at `6fae8aa9bd438f5c5e3d4122e953ffe90982b792` | The `uses` line and the commit both exist. Current `main` CI has no conclusion | CONFIGURED. Live result UNVERIFIED |
| DevOps-Bash-tools calls shared Bash CI | True on `master` at `64e74ec031b8ffda3bb4ec04766482382b0a17ff`. The published `blob/main/...` link 404s. Latest ShellCheck conclusion is `action_required` | CONFIGURED. Link STALE. Live success UNVERIFIED |
| unity-gateway is an experiment fork and not part of current deploy | Still a fork, zero workflows | NOT_CONNECTED. Classification still matches |
| phone-repair-assistant-v2 private app calls Node CI | Name absent and GET 404 | NOT_CONNECTED |
| al-dala-mobile root is only a README and has no proven independent deploy | Root listing is only `README.md`; zero workflows | Content claim VERIFIED. Automation NOT_CONNECTED |
| skills-introduction-to-github, Spoon-Knife, and Next.js are examples | All three still exist and were not treated as production automation | Matches. NOT_CONNECTED |
| Named other forks stay outside Devobs paths | browser-compat-data, edwards25519, opensource.guide, pyperformance, remix-project, sentry-docs, and server are still forks of the upstreams above | Matches. NOT_CONNECTED |
| Hub workflow map (Pages, health check, policy audit, incident, preflight, and the rest) | Matching workflow files are in the Devobs list above | CONFIGURED as files. Latest execution UNVERIFIED except the `ci.yml` runs cited above |

`ops` and `LiveOps-Integration` are owned operational repositories and are not rows in the hub repository table. `ops` has a separate source-level review. LiveOps has its own successful CI and no workflow `uses` of Devobs.

## Stale documentation to preserve, not rewrite here

- [STATE.md](../../STATE.md) and the ledger stop at PR #823. Live `main` includes merged PR #824. Do not delete the #823 record.
- [docs/DEVOBS_READINESS_CURRENT.md](../DEVOBS_READINESS_CURRENT.md) is an older narrative. Its 254-milestone sentence is not the current ledger summary.
- [Portfolio v1](PORTFOLIO_V1_READINESS.md) is a 2026-11-10 SHA-bound review. Its five SHAs, "no open PRs", ledger-at-509 note, and private-repo access are not this snapshot. In particular, devobs-saas run [42718150422](https://github.com/hamedonassar95/devobs-saas/actions/runs/42718150422) is now run-level `waiting` with a null conclusion. That does not rewrite the old job notes; it means they are not current completion evidence. Job logs were not read.
- The hub ShellCheck blob URL uses `main` on a repository whose default branch is `master`.
- The hub and portfolio links for phone-repair and DevObs AI Intelligence do not resolve for this owner.

## Limitations

- No Actions logs, secrets, variables, environments, billing data, or customer data were read.
- No production HTTP, Pages health, Render, Supabase, AWS, or identity check was run.
- A successful CI run is not a release approval. Attempt 3 on Devobs `main` was not expanded into jobs.
- `pending`, `waiting`, `skipped`, `failure`, and `action_required` were not changed or approved.
- Fork Sync success is upstream synchronization, not Devobs CI.
- 404 means this token cannot see a repository of that name. It is not a deletion certificate.
- Search totals are auxiliary. The pulls list is the open-PR inventory.
- Application tests, production checks, and a full documentation CI workflow were not run for this docs-only edit.

## Owner decisions

1. Say what happened to `phone-repair-assistant-v2` and `DevObs-ai-Intelligence-` if they should remain in the hub. Until then they stay **NOT_CONNECTED**.
2. Classify `mohammadnassar` and empty `m.n`, or archive them outside this change.
3. Decide whether `ops` and `LiveOps-Integration` should become hub rows. This page does not add them to the hub.
4. Inspect stuck devobs-saas runs [44645532444](https://github.com/hamedonassar95/devobs-saas/actions/runs/44645532444) and [42718150422](https://github.com/hamedonassar95/devobs-saas/actions/runs/42718150422). This change does not rerun them.
5. Review Devobs dependency PRs #826–#839 separately. They are not approved here.
6. Review DevOps-Bash-tools ShellCheck run [43944874252](https://github.com/hamedonassar95/DevOps-Bash-tools/actions/runs/43944874252) (`action_required`) separately.
7. Review the `ops` `main` CI failure [45549529817](https://github.com/hamedonassar95/ops/actions/runs/45549529817) separately. The cause was not read.
8. Schedule a later ledger and STATE sync for merged PR #824. This change must not edit the ledger.
9. Correct the hub ShellCheck URL from `main` to `master` only in a separate reviewed edit.

## What this change does not do

It does not merge, deploy, enable an integration, change GitHub settings, approve a dependency update, dispatch a workflow, or alter AI-9, P01, or Codex runtime gates.


---

## Devobs-only reconciliation — 2026-12-17

The portfolio inventory above is a historical snapshot from 2026-12-13. This short addendum refreshes only the Devobs repository facts; it does not re-query the other owned repositories, their visibility, default branches, or workflow states. Those rows retain their original snapshot date and must not be treated as current live evidence.

- **VERIFIED:** Devobs `main` is now `ccd856ef0fec8b6039eabc07daece77684d9d198`.
- **VERIFIED:** PR #848 was merged at `6ddd59cf40675fc748bcb92d145a9eb4f3a1a9d0` after its reviewed dependency-lock and container remediation. Its exact-head CI passed; container scanning retained one MEDIUM finding and reported no CRITICAL or HIGH findings.
- **VERIFIED:** PR #850 was merged at `ccd856ef0fec8b6039eabc07daece77684d9d198`. Main push CI run [49926373019](https://github.com/hamedonassar95/Devobs/actions/runs/49926373019) completed successfully.
- **VERIFIED:** The milestone ledger now records 352 merged milestones, with PR #848 as the latest record. The earlier 351 / PR #823 output in this snapshot is historical and was not silently rewritten.
- **VERIFIED:** The current Devobs open-PR list contains 15 entries: #828, #829, #833–#843, #847 and #851. This is a repository-specific live query, not a count for the owner's entire GitHub portfolio.
- **UNVERIFIED:** No fresh metadata inventory of the other 20 repositories was performed for this addendum. Their original 2026-12-13 values remain snapshot evidence only.

No PR was merged, closed, or deployed by this addendum. P01 remains BLOCKED / NO-GO, AI-9 remains BLOCKED, and Codex runtime remains OPEN.
