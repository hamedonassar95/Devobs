# KI evaluation exposure incident

**Disposition:** `EXPOSED_NOT_INDEPENDENT` applies to the existing sealed V2
partition. Treat it as consumed for independent evaluation. Preserve the frozen
datasets and historical reports for integrity and provenance. Historical
development scores remain development diagnostics.

## Incident and cause

**Owner-reported:** A development-agent session exposed records from the
existing sealed V2 partition. The contaminated session transcripts and tool
outputs are outside the remediation scope. The exact command, time and number
of records exposed are **UNVERIFIED**. This record contains no evaluation rows,
labels, prompts or excerpts.

**VERIFIED (repository design):** The public development checkout contains
the development and sealed partitions in the same V2 JSONL files. The runtime
evaluation guard controls the evaluator entry points, while general agent tools
can read files directly. That shared access is the control failure. The
procedural seal could not preserve independence once a development agent saw
sealed records. See [routine CI isolation](EVALUATION_CI_ISOLATION.md).

## Containment and review

- Block Gateway V2 optimization until a human reviews this remediation.
- Exclude the sealed V2 partition from acceptance, independent scoring,
  calibration, feature selection and threshold tuning. Keep the metric
  contract inactive and `PENDING_HUMAN_REVIEW`.
- Preserve historical files byte-for-byte. Use only raw-byte fingerprints for
  integrity checks under this remediation.
- Keep P01 and AI-9 `BLOCKED` and Codex runtime `OPEN`.
- Apply the [development access policy and independent holdout design](EVALUATION_ACCESS_POLICY.md).
  A replacement holdout and its execution boundary require separate review.

## Historical integrity evidence

**VERIFIED (raw bytes):** Each of the four JSONL files and three reports
matched its corresponding Git blob at main
`5a019511b0971e072266cf5308183ea769a9b023`. The aggregate dataset hashes use
the same filename and NUL-byte framing as the original manifests.

| Artifact | SHA-256 |
| --- | --- |
| V1 dataset | `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9` |
| V2 dataset | `9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e` |
| V1 KI-3 baseline report | `a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6` |
| V2 development baseline report | `979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38` |
| Gateway V1 development report | `998ed2efeaa64eae1f0ca5fe7abbd79fda46a8ee909f885243e44d0f89158b53` |
