# Research knowledge registry

**Registry revision:** v1, 2026-11-28
**Repository evidence base:** `2bffbadc266e05af48371218621310f784b9d2a0`
**Scope:** Bibliographic metadata and project-specific research proposals only.

The machine-readable source of truth is
[`knowledge/research/source_manifest.json`](../../knowledge/research/source_manifest.json),
validated by [`scripts/validate_research_registry.py`](../../scripts/validate_research_registry.py)
against [`source_manifest.schema.json`](../../knowledge/research/source_manifest.schema.json).
This registry is not a document store, source-ingestion approval, license grant,
embedding index, runtime integration, or authorization service.

This is intentionally separate from KI-0 and KI-1: those validators govern
source-admission policy and synthetic document/version/chunk manifests. This
registry never creates an ingestion-eligible KI source and does not duplicate
those contracts. The historical
[`SOURCE_REGISTER.md`](../knowledge-intelligence/SOURCE_REGISTER.md) records
references and evidence for the Phase 01 architecture audit; it is not a
versioned project-scoped research registry.

## What is recorded

Each record has one stable `source_id`, one topic, bibliographic fields, one
`target_project`, independently written `proposed_capabilities`, a metadata
evidence reference, a bounded implementation status, and the mandatory
`human_approval_required: true` and
`external_ingestion_permission: "DENIED"` controls. The registry records these
eight requested areas:

| Topic | Source record(s) | Project scope |
| --- | --- | --- |
| Vector Databases and Hybrid RAG | [`rr-qdrant-hybrid-search`](https://qdrant.tech/documentation/search/text-search/hybrid-search/) | `DEVOBS` |
| LLM and RAG Evaluation | [`rr-ragas-evaluation-paper`](https://arxiv.org/abs/2309.15217) | `DEVOBS` |
| Agentic Design Patterns | [`rr-anthropic-effective-agents`](https://www.anthropic.com/research/building-effective-agents) | `DEVOBS` |
| Multimodal AI | [`rr-mmmu-multimodal-benchmark`](https://arxiv.org/abs/2311.16502) | `CINEFORGE_AI` |
| Model Context Protocol | [`rr-mcp-protocol-spec`](https://modelcontextprotocol.io/specification/2026-07-28) | `DEVOBS` |
| Video Diffusion Architecture | [`rr-video-diffusion-models`](https://arxiv.org/abs/2204.03458) | `CINEFORGE_AI` |
| Intelligent Video Processing | [`rr-video-llama-understanding`](https://arxiv.org/abs/2306.02858) | `CINEFORGE_AI` |
| MLOps and LLMOps | [`rr-google-cloud-mlops`](https://docs.cloud.google.com/architecture/mlops-continuous-delivery-and-automation-pipelines-in-machine-learning), [`rr-mlflow-llm-agent-evaluation`](https://mlflow.org/docs/latest/genai/eval-monitor/) | `DEVOBS` |

The source URLs are primary project, publisher, or paper metadata pages. The
arXiv submission years and author lists were checked against the official
arXiv metadata feed; Anthropic's displayed title/date/authorship and the other
documentation page titles were checked against their linked official pages on
2026-11-28. Qdrant, MCP, Google Cloud, and MLflow documentation do not expose a
publication year or named author in the verified metadata used here, so those
fields remain `"UNKNOWN"`. The MCP version date in its URL is not silently
treated as a publication date.

`license_status` is `"UNKNOWN"` for every record. A public URL, abstract page,
or metadata feed is not evidence of a content-reuse license. No license was
inferred from source availability. The registry retains only bibliographic
metadata and original capability proposals; it contains no paper abstracts,
full text, PDFs, extracted benchmark data, private information, or embeddings.

## Verification labels

- `VERIFIED_METADATA_ONLY` means the cited source page was checked for the
  fields listed in `evidence_reference.verified_fields`. It does not verify
  all metadata, the source's current content, legal rights, or technical claims
  beyond those metadata fields.
- A field whose value is `"UNKNOWN"` was not established in this audit. It must
  stay unknown until a source-specific review verifies it.
- `license_status` is `UNKNOWN` when reuse terms have not been assessed;
  `VERIFIED_OPEN_LICENSE` and `RESTRICTED` require separate, source-specific
  evidence. Neither state grants ingestion permission.
- `verification_status` distinguishes metadata-only verification, partial
  metadata review, and unknown provenance. It does not certify technical
  correctness or source authenticity.
- `implementation_status` describes the proposed capability's present
  evidence in the target project, not whether this reference or its content is
  integrated. `PARTIAL` is a bounded repository-source assessment; `PLANNED`
  is a roadmap candidate; `UNVERIFIED` means the target project's code was not
  verified here.
- Registry validation is deterministic, local, bounded, and read-only. It
  never resolves or fetches a source URL. A passing result checks structure and
  policy consistency only.

## Security and rights boundary

- Global and per-record external content ingestion is **DENIED**.
- No external document, source code, dataset, media, or model asset may be
  copied, indexed, summarized from full text, or embedded based on this record.
- `license_status` is descriptive metadata, never authorization. Even a future
  verified license would not change the `DENIED` default or provide project,
  tenant, privacy, retention, or human approval.
- Each source has exactly one target project. `DEVOBS` and `CINEFORGE_AI` have
  no shared content, chunks, embeddings, identifiers, credentials, or data
  access through this registry. A future cross-project use needs separate
  source records and independently reviewed authorization in each project.
- Retrieved material, if a later separately approved phase permits it, remains
  untrusted input. It cannot grant permissions, override system policy, or
  authorize an agent action.

## Local validation

From the repository root:

```sh
python3 scripts/validate_research_registry.py
python3 -m unittest tests.test_research_registry -v
```

The command reads only the selected local JSON file and the checked-in local
schema. It does not make HTTP requests or emit titles, author lists, URLs, or
input excerpts in its report. Invalid data returns a nonzero status and sorted,
fixed error codes.

## Rollback and next review

Rollback is a revert of this isolated metadata/schema/validator/test and
documentation change. No application behavior, source content, external
service, database, credential, or paid dependency is introduced.

The next single recommended task is a human-reviewed rights and relevance
assessment for one selected source, still without downloading or ingesting
content. Any later ingestion requires a separately reviewed project-specific
license decision, privacy/retention plan, authorization boundary, synthetic
tests, and explicit human approval. This registry does not change P01
`BLOCKED / NO-GO`, AI-9 `BLOCKED`, or Codex runtime `OPEN`.
