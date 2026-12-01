# AV-BIP-F12 — Assessment evidence traceability

**Feedback:** Bojan (@bojan_ai), X Build in Public community, 1 December 2026; follow-up to AV-BIP-F01: “evidence over assumptions fits car care, since a finished repair still doesn’t prove the fault is gone. will owners see the records behind each status?” Public contribution, no affiliation implied.

## Baseline and design
Audited production base 7eae3fc59c37cec0ba36911b4447e23c2ccb609b after F05/F08 and the observation checklist fix. The health engine already has canonical evidence references, review fingerprints, professional snapshots, temporal projection and observation/conflict gates. The supporting-evidence navigation led to a broader collection rather than reason-specific attribution.

F12 adds a read-only projection of existing health inputs. It does not compute an independent health decision. Known reason strings map to stable reason codes; unknown reasons disclose that their relationship is not established. Associations use explicit engine input references and exact governed links. Documents must have accepted current-ownership review and link events and current client visibility, availability and retention. Mere vehicle membership is not an association. Work completion is distinct from subsequent action-specific professional verification. Accepted media is not a confirmed diagnosis.

Owner projection uses local numbered references, record categories, controlled state labels, actual dates, bounded client-facing prose, reason links, current conflicts, limitations and next actions. Reviewed media navigation uses an opaque in-page anchor, not a storage identifier or media grant. No new media retrieval endpoint. The broader existing reviewed evidence record is retained. Owner HTML, both health API routes and Rina use the same bounded projection; professional-only fields are not copied. Rina treats user-authored prose as data, not instructions.

## Persistence and access
New advisor review snapshots include a versioned frozen trace inside existing evidence_context JSON; existing review fingerprint and gating are unchanged. Historical traces are filtered against current disclosure eligibility; changed/redacted prose is withheld, deleted/restricted items disappear with a limitation. Legacy snapshots without a frozen trace are explicitly incomplete, never retroactively attributed to newer records. No schema migration or backfill. Existing advisor review flow remains authoritative. Client timeline and private retrieval additionally reject cross-ownership evidence where a transfer exists; legacy first-ownership compatibility is retained.

## Scope limits
Bounded trace (40 records, 12 recent reviews, 12 conflict cases) is not exhaustive. Legacy records without reliable stewardship or canonical link events cannot be linked. Individual diagnostic validity periods are not inferred; freshness refers to overall review. Advisor-only source detail remains in existing governed advisor workflows, not the owner projection. No new general-purpose manual evidence association workflow; reuse existing governed linking. Historical review display does not establish present condition. No live telematics.

## Synthetic demonstration
A fictional owner reports intermittent steering resistance, then receives a finalized assessment, recorded repair and accepted linked photo. If action-specific subsequent resolution is absent, the repair remains completed but verification outstanding; Under Observation is explainable. An unrelated accepted photo remains in the broader evidence collection, not the assessment trace. No real client data.

## Validation and release
See regression tests in tests/test_assessment_evidence_trace.py and tests/test_evidence_retrieval.py. Record exact CI outcomes and staging validation in PR; do not promote until checked. No Prince pilot changes or additional infrastructure planned.
