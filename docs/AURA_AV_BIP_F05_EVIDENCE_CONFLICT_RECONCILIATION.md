# AV-BIP-F05 — evidence conflict reconciliation and professional authority

**Feedback:** Aakash Mahajan (@AakashM_25), Build in Public community, X, 30 November 2026. Quotation supplied by the founder: “Under Observation” is a trust feature disguised as a status. Most dashboards lose users the first time they’re confidently wrong. When records and a mechanic’s assessment disagree, which one wins in Aura?

Aakash is credited as a public feedback contributor, not an Aura affiliate. Related feedback: Bojan and Deep; PRs #364–366. This is a separate extension, not a second health engine.

## Audit
- Existing concern progression reconstructs canonical resolved/reopened/corrected events; recurrence is separate from diagnosis.
- Finalized assessments and append-only assessment addenda preserve professional findings. Finalization is not independent verification. Historical ingestion and retrospective treatment attestations already handle narrower reconciliation; neither provides a cross-record overall-health conflict gate.
- Existing evidence review, linkage, treatment outcomes, advisor health snapshots, freshness and authorization remain authoritative. No arbitrary evidence score or newest-record precedence is introduced.
- Existing Rina provider context uses bounded role-aware vehicle projections.

## Design
Read-only candidate detection using structured same-scope references and documented dates. Automatic cases: opposed outcomes at the same observation time, possible recurrence after closure, critical-to-healthy assessment changes requiring verification, potential same-finalization-time assessment disagreements, and incompatible work attestations where the denial is dated on or after recorded completion. Other comparable opposing findings can be explicitly registered by an advisor. Differences over time or scope are not automatically diagnoses or proof of previous error. No free-text similarity inference.

New additive table `evidence_conflict_decisions`: immutable versioned decision history, same-ownership case key bound to source snapshots, actor, timestamp, state, reason, verification requirements, resolution category, selected finding and accepted evidence with relevance attestation. Automatic candidates are recomputed from existing records; durable identification begins on first advisor registration, not a fabricated detection date. All later decisions append. Reconciliation requires prior professional review, accepted current-stewardship evidence, specific relevance and, for supported concern/treatment subjects, existing governed links. System-level assessment links are not supported by the existing schema: explicit advisor relevance is the binding, not independent verification. Evidence withdrawal returns the effective case to monitoring without rewriting past decisions. No original records mutated. Separate existing health review still required for Stable. Current critical finding retains immediate review priority.

Client sees a bounded uncertainty condition and client-visible structured facts only. Advisor sees both source references, decisions, rationale and requirements. Rina uses minimized structured pairs; raw rationale remains in the protected workspace. Driver does not receive the detailed conflict list.

## Limitations and release
Initial structured scope is not exhaustive: raw WhatsApp/diagnostic text, free-form hypotheses, different record IDs for the same real-world component and cross-source semantic matching require advisor attribution or future governed structured findings. Automatic candidates not yet registered can change when their source is corrected; no automatic durable detection job is added. Assessment timestamps are finalization dates, not inspection dates. No independent evidence ranking or automatic diagnosis. No automatic health-status change on reconciliation. Access uses existing advisor model. App-level immutability does not protect against privileged direct SQL. Existing stewardship and deletion policies need lifecycle review before broad rollout. No real customer data inspected.

Synthetic demonstration: fictional vehicle, earlier engine assessment Critical, later Healthy. Aura flags possible change, preserves both assessments, remains Under Observation until adequate verification/review. Advisor records the repeat-test evidence, records condition_changed, then separately considers a new health review. No real plates, VINs or customer records for screenshots.

Deployment: CI and PostgreSQL migration rehearsal first; isolated staging with synthetic records; validate authenticated owner/advisor flows, evidence withdrawal, and health/Rina behaviour. Fresh recoverable production backup, review of migration and explicit promotion required before production; app rollback can leave additive table in place. Never downgrade a populated ledger. No new hosting service required.
