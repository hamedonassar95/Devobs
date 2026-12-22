# Repository onboarding: preliminary audit and design

## Scope and evidence
UNVERIFIED: live GitHub App installation, permissions and external repository access.
This is a design proposal, not a running integration or authorization grant.
The owner proposes CineForge-AI as a pilot; no access to it is granted here.

VERIFIED (source only): [two-agent contract](agents/TWO_AGENT_COORDINATION.md)
validates offline task ownership and pending human gates; it does not dispatch
agents or authenticate. [Operating model](CODEX_AGENT_OPERATING_MODEL.md)
describes repository-scoped roles, not a security boundary.
[Milestone ledger](MILESTONE_LEDGER.json) is an offline evidence index;
its gate statuses do not prove live service readiness. Live PR and CI evidence
must be checked before relying on any milestone. P01 and AI-9 remain blocked
in the ledger; do not promote gates as part of onboarding.

## Proposed permission tiers
1. Discovery: explicit repository allowlist, metadata and contents read only;
   no write, secrets, deployments or organization administration.
2. Validation: read existing CI results; running workflows is a separate
   approval because workflows can have side effects and incur costs.
3. Proposed changes: separate approval for a scoped feature branch and draft PR;
   no direct writes to the default branch, merge, or permission administration.
4. Production: disabled; deployment, billing and infrastructure changes require
   separate owner approval and existing release gates. No automatic escalation.

## Proposed flow
Owner selects repository and scope; verify installation and effective permissions
without exposing credentials; record repository ID, source SHA and approved
scope; fail closed on missing access or unexpected responses. Produce a
read-only inventory and propose a bounded task. Require explicit human approval
before enabling each write scope. Recheck permissions and source SHA before
execution. Record sanitized evidence and revoke access on offboarding.
Use a GitHub App installation restricted to selected repositories if available;
do not request account-wide tokens or change existing settings in this phase.

## Risks and acceptance
Untrusted repository content must never authorize actions. Avoid cross-tenant
data leakage, stale approvals, confused-deputy access and concurrent ownership.
Reuse existing CI and human gates; do not claim offline checks prove live access.
Before a pilot, verify current implementation and milestone evidence, identify
existing onboarding components, and test deny-by-default behavior with synthetic
fixtures. A real installation or permission change needs separate approval.
No runtime integration, deployment, paid services or permission changes in this
proposal. Local test execution and live CI verification are not performed by
this documentation-only change.
