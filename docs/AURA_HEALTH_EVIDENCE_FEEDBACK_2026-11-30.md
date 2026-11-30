# Aura V2 — Evidence-aware vehicle health
Date: 30 November 2026. Status: draft implementation; not deployed.

## Community feedback
Reported by the founder from his Build in Public post via @AjeboVybz:
- Bojan (@bojan_ai): “an under observation status is more honest than a green light that hides a maybe. what moves a car out of that status in aura?”
- Deep (@deeponailabs): “put the date on each status, old notes mislead.”

Credit is for public feedback only; no affiliation implied. Original post links not supplied.

## Audit baseline
Main revision 786ce581cf8ce314b4794e60090a3691ec33d863.
The legacy engine begins at 100; green at >=80 requires neither a professional assessment nor positive evidence. Dashboard displayed calculation generated_at as last assessed. Existing VehicleAssessment, CarFault, VehicleEvent, TreatmentAction/Outcome and VehicleHealthSnapshot are retained. Advisor fleet grouping used queue priority rather than health status. Rina's current provider context has authority filtering and treatment boundaries, but did not contain the same overall status projection.

## Changes and decisions
- Existing legacy score remains internal; no scoring rewrite in this change. Existing critical/attention rules are conservative operational review signals, not diagnoses.
- Stable additionally requires current-ownership finalized assessment with healthy recorded systems, no monitoring/immediate findings, no unresolved concern or open treatment action, later verified action-specific resolution for completed actions, and explicit advisor approval linked to unchanged evidence and a future review date. A completed repair is not resolution.
- Under Observation is the safe result for missing, changed, stale or conflicting evidence. Critical assessment findings retain Critical Review Required. An advisor can increase caution; a reassuring override cannot bypass candidate status. Existing historical critical signals and score may still require reconciliation.
- No universal expiration interval. Advisor documents an evidence-specific rationale and next review date (UTC date boundary); unknown freshness is not a deterioration finding. Freshness currently describes the overall review window, not individual evidence-type policy.
- Existing snapshots extended with nullable evidence_context, reviewed_by_user_id, review_due_at and review_reason. No backfilled timestamps. Manual review appends snapshot with previous/new status, evidence fingerprint and references. Existing legacy snapshots retained. Advisor history endpoint exposes review details; client history keeps private rationale and references out.
- Date shown as assessment finalization, not inferred inspection time. Latest relevant public evidence date is deliberately bounded to finalized assessments and accepted review events. Status-established date only shown when documented; repeated same-state review retains known date.
- Rina provider receives minimized health status projection, not raw advisor review notes or references.
- No new hosting or unrelated features. Draft branch only.

## Validation and release gates
Policy regression cases include absent review, stale/unknown review, changed evidence, authorized fresh review, open concerns, critical override, completed repairs without outcome, contradictory outcomes and insufficient provenance. CI must pass and SQLite/PostgreSQL migrations, full workflow, cross-ownership visibility, concurrent review/reconciliation, mobile and desktop rendering must be exercised before release. Verify status changes from event writes and expiration; current computed changes are not comprehensively persisted as transition events. Evidence fingerprint currently conservatively invalidates on vehicle event changes; tune relevant-event scope after testing. Per-evidence-type review windows and full contradiction/supersession reconciliation remain follow-up work. Client-visible supporting references need authorized presentation, not raw internal IDs.

## Synthetic screenshot scenario (never production seed)
Demo vehicle AURA-DEMO-HEALTH-001, fictional 2021 Mercedes-Benz GLE 450. No VIN, plate, owner name, phone, email or actual case. Illustrative events: 24 Nov 2026 observation recorded; 28 Nov 2026 completed steering intervention; 30 Nov professional review; follow-up verification outstanding. Show Under Observation; after a separately recorded verified outcome, fresh finalized assessment, resolved concern, documented advisor review, show Stable where eligible. Dates are demonstration data only. Screenshot the overview, advisor review, history, and Rina explanation after tests pass. Do not publish as deployed before verification.

## Release
Back up the target database; rehearse migration b6e2a9c4d730 on a disposable staging copy, run policy and application/authorization tests and verify migration head; deploy only from reviewed merge and validated staging. Do not deploy to the Prince live pilot automatically. Downgrade removes new review metadata: export/retain records and use a reviewed recovery plan instead of blind downgrade.
