# AV-BIP-F07 / AV-BIP-F08 — Health status exit criteria and observation protocol

Feedback supplied by the founder, Build in Public community on X, 30 November 2026.

- F07 @Lisitybop: “Under observation is a much more honest status”. Transparency principle reinforcement, not a separate feature.
- F08 Murtaza (@ZaidiMurtaza1): “the exit rule is where statuses like this usually get fuzzy. what takes a 2013 car with 127k km out of ‘under observation’: a set window with no new symptoms, or only a mechanic signing it off?”
- Credits are for public feedback, not affiliation. Builds on Bojan, Deep and Aakash (F05, PR #367).

## Audit and implementation plan
Existing vehicle intelligence consumes canonical concerns, assessments, maintenance events, treatment actions and outcomes. Its evidence token and authorized, dated health snapshot review already control Stable. F05 adds versioned reconciliation. No duplicate status engine: extend the same evidence gate with current-stewardship observation decisions; derive the checklist from actual blocker rules and existing review gate; add advisor workspace, owner display, Rina projection, migration and tests.

## Exit matrix
- No initial assessment: finalized scoped professional assessment.
- Missing maintenance history: disclose information gap, obtain available relevant records and baseline assessment; baseline review can establish existing overall eligibility without reconstructing unavailable history. A recorded service does not prove complete coverage. No invented service events.
- Open concerns / assessment findings: use existing professional concern and assessment workflow; no closure inferred from lack of reports.
- Completed treatment: later action-specific professional outcome required; open treatment remains a blocker.
- Corrections / contradictions: existing assessment corrections and F05 reconciliation.
- Monitoring: actual concern-linked accepted evidence, documented operating distance, conditions, technically justified duration, observed date, advisor verification method, findings, limitations. No universal interval or target. Monitoring protocol is distinct from concern closure and overall review.
- Review due / evidence changed: matching evidence-bound authorized overall health review and documented review window. Due date never automatically clears a protocol.
- Safety: existing critical finding takes priority. Do not recommend operating to satisfy monitoring targets. Escalation request is not an independently verified critical finding.

## Storage and workflow
Add observation_decisions, versioned per car/ownership/concern, immutable at ORM layer. Store plan, state, professional decision, actor/time, result and evidence reference. New operating protocol has actual record-start time, baseline, operating conditions, required distance/time (no defaults), technical rationale, review date, completion and escalation requirements. Result must establish actual mileage, observation date, confirmed symptom-free operation and conditions, accepted current-ownership concern-linked evidence captured within interval, relevance, procedure and limitations. Recurrence blocks clearance; evidence withdrawal reopens effective verification. New plan after recurrence is an explicit new version. Canonical concern closure and overall health review remain separate. Observation protocol versions/effective states are included in existing evidence fingerprint. No automatic health-status transition from a completed protocol. No new public diagnosis.

## Limitations
Initial protocols cover operating monitoring for existing concerns; stationary-only diagnostic tests use existing professional assessment/treatment verification workflow. No universal mileage/duration, no live telematics, no independent validation of professional attested odometer or textual methodology, no direct SQL immutability guarantee, no auto detection from silence or unstructured notes, no backdated plans. Maintenance gaps remain contextual, not categorical proof of risk. Existing health engine legacy scoring and conservative gates retained. Safety-critical assessments retain priority. Existing advisor identity model retained. Protocol metadata is visible to owner only for client-visible concerns; raw professional notes remain protected. Automatic status changes from existing read-only engine are not all persisted as new snapshot rows. Manual browser/mobile and live Rina validation, production recovery backup and combined staging rehearsal required before release.

## Synthetic demonstration
Fictional GLK 350 with no real identifiers: intermittent concern, advisor defines appropriate conditions and a test-only operating requirement; review date passes with no documented usage, state remains Under Observation. Accepted actual operating evidence and separate professional verification complete one protocol, but other open concerns and health review still block Stable. No actual client record or diagnostic recommendation.

## Deployment
Combined F05/F08 PR #367. Alembic chain b6e2a9c4d730 -> f05c9a7e2b41 -> f08b3c7d2e51. Additive only; no backfill. Never downgrade populated ledgers. Validate CI, isolated staging migration and synthetic behavior, authenticated interfaces and recovery backup before promotion. Production and Prince unchanged until release. Test results to be recorded against exact commit in PR.
