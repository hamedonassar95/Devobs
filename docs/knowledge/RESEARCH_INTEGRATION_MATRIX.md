# Research integration matrix

**As-of date:** 2026-11-28
**Devobs source revision:** `2bffbadc266e05af48371218621310f784b9d2a0`
**Registry:** [`source_manifest.json`](../../knowledge/research/source_manifest.json)

This matrix maps metadata-only references to possible future work. It does
not import or connect source content. `implementation_status` is about the
proposed capability in its single target project; it is not a status for the
source itself.

## Devobs

| Topic / source | Existing evidence in Devobs | Status | Safe future use and boundary |
| --- | --- | --- | --- |
| Vector databases / hybrid RAG — `rr-qdrant-hybrid-search` | KI-3 has a deterministic, in-memory BM25 lexical baseline and frozen synthetic evaluation. KI-4/6 are roadmap items; no vector database is introduced by this registry. See [retrieval engine](../knowledge-intelligence/RETRIEVAL_ENGINE.md) and [roadmap](../knowledge-intelligence/ROADMAP.md). | `PLANNED` | Compare a separately reviewed local vector adapter to the frozen synthetic baseline; keep hybrid fusion out of runtime until rights, scope, resource, deletion, and authorization contracts pass. |
| LLM/RAG evaluation — `rr-ragas-evaluation-paper` | KI-3 reports synthetic lexical retrieval metrics and citation checks. It does not score generated answers or invoke an LLM judge. See [evaluation report](../knowledge-intelligence/RETRIEVAL_EVALUATION.md). | `PARTIAL` | Use as a research pointer for evaluation dimensions only. Any model-based judge or external call needs a separate budget, privacy, quality, and human-approval decision. |
| Agentic design — `rr-anthropic-effective-agents` | Devobs has an advisory policy and explicit deny rules for privileged actions, plus a human-supervised multi-agent workflow. These are repository contracts, not proof of autonomous runtime behavior. See [AI Intelligence Core](../AI_INTELLIGENCE_CORE.md) and [multi-agent workflow](../AI_MULTI_AGENT_WORKFLOW.md). | `PARTIAL` | Review bounded workflow patterns against the existing authority boundary. Retrieved text cannot approve an action or widen permissions. |
| Model Context Protocol — `rr-mcp-protocol-spec` | The repository has optional, separately scoped MCP examples and integration documentation. They do not prove a live MCP handshake or generalized knowledge integration. See [integration inventory](../integrations/README.md). | `PARTIAL` | Map capability minimization and read-only scope for a possible adapter; no endpoint, server, credential, or tool is activated here. |
| MLOps — `rr-google-cloud-mlops` | Devobs provides CI, validation, security checks, and manually governed release gates. It has no verified end-to-end model training/deployment pipeline. | `PARTIAL` | Reuse existing CI and approval controls if a later model-lifecycle task is approved; do not translate reference architecture into an automatic production release. |
| LLMOps — `rr-mlflow-llm-agent-evaluation` | Current evidence is KI-3's local synthetic evaluation, not an MLflow deployment, production trace store, or LLM judge. No MLflow dependency is added. | `PLANNED` | Evaluate only a local/offline contract against current metrics before considering tooling; keep telemetry content-free and opt-in. |

## CineForge-AI

| Topic / source | Registry mapping | Status | Boundary |
| --- | --- | --- | --- |
| Multimodal AI — `rr-mmmu-multimodal-benchmark` | Assigned solely to `CINEFORGE_AI`. | `UNVERIFIED` | CineForge source architecture and its evaluation path were not inspected in this Devobs-only task. No benchmark questions, media, or dataset are copied. |
| Video diffusion — `rr-video-diffusion-models` | Assigned solely to `CINEFORGE_AI`. | `UNVERIFIED` | No CineForge model configuration, weights, training data, or live generation was examined. Do not infer model compatibility from this reference. |
| Intelligent video processing — `rr-video-llama-understanding` | Assigned solely to `CINEFORGE_AI`. | `UNVERIFIED` | No audio/video pipeline or model integration was reviewed. This is a bibliographic pointer only; no media is ingested or processed. |

The project identifier is a strict scalar enum (`DEVOBS` or `CINEFORGE_AI`),
not a list. The validator rejects a record targeted at both projects. Shared
metadata in this repository grants no access to either application's data. If
CineForge later needs a source, a separate CineForge-owned implementation
branch must inspect that repository's instructions, architecture, rights,
identity, privacy, and approval requirements first.

## Cross-project controls

- No shared content, tenant identifiers, document chunks, embeddings, model
  artifacts, credentials, API calls, databases, or runtime adapters.
- No project automatically inherits another project's source decisions.
- Every ingestion permission remains `DENIED`, including when a source URL is
  public or a license status later changes.
- The checked-in `implementation_status` values are review labels grounded in
  repository source evidence where available. `UNVERIFIED` is intentional for
  CineForge, because this task does not change or inspect that repository.
- All statuses are source snapshots at the stated revision, not hosted service
  health or production readiness.

## Decision boundary

The only next task proposed is to choose one reference and make a human-reviewed
metadata/rights assessment. Do not download full text, datasets, model weights,
or media as part of that assessment. Any code, ingestion, runtime connection,
or cross-project reuse requires a separate reviewed task and explicit human
approval. P01 and AI-9 readiness are unaffected.
