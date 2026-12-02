# Aura F13 — Controlled release and privacy decision record

Date: 2 December 2026
Status: DRAFT — not approval, not a certification, not permission to activate or delete data.
Owner for decision: Ajebo Fix Ltd management, with responsible privacy/security reviewer to be designated.
Related: AV-BIP-F13, PR #371, docs/AURA_AV_BIP_F13_OWNER_CONTROLLED_SHARING.md.

## Verified baseline and scope

Canonical 22d68b0: all 31 returned CI workflows passed. Isolated staging 26bdd91, deployment cf7f9c0a-1db0-4106-a28c-b6c846746504, online app and PostgreSQL. Founder manual acceptance: initial functional 10/10 and refined visual/recovery 6/6, including actual expired confirmation denial and restart button visible (restart navigation not independently tested). No real customer records used. Runtime log lines not independently inspected. Latest pilot gate changes require fresh CI and staging acceptance. Production still cee81a6 (F12); no sharing or retention apply activation. Prince pilot is outside scope.

Initial release is recipient-bound, dated, partial assessment disclosure, not full medical file, independent verification, inspection certification, ownership transfer, a public vehicle directory, or statutory data-portability compliance. No anonymous links, PDF/raw files, public evidence, automated Rina action, new paid email delivery, or real-data deletion.

## Draft data privacy impact assessment / processing record

Purpose: allow a verified current owner and an actively opted-in authenticated recipient to examine an evidence-linked vehicle assessment for a specific buyer/mechanic purpose. Support accountability and avoid misleading status-only disclosure.

Data subjects: owner, recipient, potentially other people identifiable through recorded facts. Data classes: vehicle description, masked VIN, recorded mileage, assessment findings/status/dates and source categories, current ownership references, recipient identity and credential-state digest, random credential hashes, enrollment/grant IDs and timestamps, audit actor/actions. These are potentially personal data even if identifiers are masked. No raw source documents, personal contact details of owner, financial/medical details, private messages or private advisor notes disclosed in the recipient view. Recipient email is shown to the intended owner after opt-in; disclose that to recipient in notice before launch.

Flow: authenticated opt-in/password -> hashed short-lived enrollment -> current owner scoped preview -> explicit signed confirmation -> recipient-bound hashed invitation -> read with current identity, stewardship, evidence digest and expiry rechecks -> revoke/invalidate -> retention review. Canonical vehicle records are independent.

Necessity/proportionality: mandatory adverse findings and missing records protect against selective reassurance. Only current ownership scoped, allowlisted fields; same snapshot for both purposes initially. Active duration is selectable, maximum 30 days; recommend initial pilot participants choose 24 hours. Access is revocable; copied information is not retractable. Distinguish access duration from storage duration. Rina sees availability only.

Proposed lawful basis to review: requested disclosure initiated by owner and explicit recipient opt-in for their account; determine contract necessity or specific freely given consent as applicable, and separate justified basis for security/audit retention. Owner's authorization is not consent on behalf of other people. Record basis per processing activity and any legitimate-interest assessment; do not treat opt-in as blanket legal consent. Confirm lawful basis and transparency for processor/third-party handling.

| Risk | Existing control | Remaining review |
|---|---|---|
| Recipient misidentification | Password-backed active opt-in, hash-only code, bound account identity | Legacy verification timestamp may not establish mailbox possession. Confirm identities through existing verified relationship for narrow pilot; no general enrollment until fresh mailbox policy approved. |
| Unauthorized disclosure | Sole active ownership, both-party explicit consent, scoped projection, authorization rechecks, revocation, no public bearer link | Verify deployed configuration, request-body logging and cross-writer races; do not equate tests with exhaustive guarantees. |
| Misleading buyer/repair decisions | Conflicting findings, missing evidence, review status and limitations retained | Clear user notice; no roadworthiness claim; recipients advised to obtain independent assessment. |
| Copies after revocation | Notice and future-access denial | Residual copying/redistribution risk; recipient purpose restriction and incident process. |
| Excess retention | Terminal snapshot minimization CLI, disabled apply | Approve periods, audit/enrollment purge implementation, backup lifecycle, holds and rights requests before applying. |
| Access abuse | Rate limits, transaction locking, pilot allowlist | Confirm existing shared Redis limiter in production; test configuration without exposing secret values. |
| Hosting / cross-border processing | Existing isolated hosting and access controls | Confirm controller/processor roles, agreements, hosting/backup geography, transfer basis and subprocessors. |
| Data-subject rights and incidents | Existing security foundations and minimal audit | Designate accountable contact, verify identity, document response/escalation and correction/deletion process. |

DPIA determination: treat this as potentially consequential disclosure and complete review before real-user activation. If high residual risk remains, consult NDPC before processing where required. This is a preliminary technical assessment; no legal approval or determination of regulatory classification/registration is made.

## Draft retention decisions (proposals, not statutory periods)

| Record | Proposed pilot rule | Implementation status |
|---|---|---|
| Opt-in credential | 10-minute validity, no reuse | Implemented; metadata purge not implemented |
| Enrollment metadata | Review removal 7 days after expiry/consumption | Proposed; no purge job |
| Authorization snapshot | Keep while valid; consider minimization 30 days after terminal state | CLI dry-run and guarded apply available; no approved live execution |
| Minimal grant and audit ledger | Review 90 days after terminal state; retain longer only with documented necessity/hold | Proposed; no deletion implementation |
| Canonical vehicle history | Existing clinical/record retention policy, separate from sharing | Not modified |
| Backups | Establish existing retention and restoration handling; avoid reinstating expired/revoked access | Period and procedure unverified |

Before deletion: approve lawful necessity and periods, identify disputes or preservation holds, document deletion/backup handling and DSAR workflow. Keep apply flag false. Neither this document nor an operator command supplies legal approval. Manual dry-run counts only after approval; no automatic deletion or new scheduler.

## Release controls and runbook

1. Re-run all required CI on exact reviewed head, including pilot eligibility, existing auth, F12 and PostgreSQL/browser tests. Stage new revision with synthetic fixtures only; verify pilot deny behavior in CI and staging smoke. No new infrastructure.
2. Confirm existing production deployment and DB/Redis operational, migrations reviewed and recovery/backups verified; no production database or credentials inspected by this document. Confirm no request-body logging/analytics in sharing path. Resolve remaining privacy decisions, designate accountable reviewer and record approval.
3. Separate deployment from feature activation: only after explicit approval, merge reviewed PR to main (auto-deploys), with VEHICLE_RECORD_SHARING_ENABLED absent/false and VEHICLE_SHARING_RETENTION_APPLY_ENABLED absent/false. No automatic feature activation. Validate migration head f13d2a8c4e65, app health, existing authenticated owner/advisor workflows and unauthenticated/disabled sharing denial. Coordinate rollback: turn feature off; retain additive schema; do not destructively downgrade nonempty grant/enrollment/audit history.
4. Initial pilot only after separate privacy and activation approval. Require existing known consenting accounts, independent owner/recipient, no public registration changes. Proposed 2–4 named accounts verified privately, no account IDs or PII in issue/docs. Configure explicit comma-separated positive account IDs (max 20, invalid/empty config denies all) and global flag true only for approved pilot. Hard-pinned synthetic QA exception; hosted non-QA uses allowlist. Both parties checked at enrollment, preview, confirmation, redemption/read and management; original author revocation remains available with feature on. No blanket enable switch. Restrict pilot operationally to 24-hour grants; longer durations remain technically available until separately constrained.
5. Stop conditions: unauthorized access, secret/body logging, misleading disclosure, migration/availability regression, or privacy incident. Disable sharing globally; investigate, preserve necessary audit evidence and handle affected parties. Removing account IDs blocks current access while excluded; revoke existing grants before removing/readding accounts (a grant not observed while excluded could otherwise become accessible on re-add). Do not re-add before review; observed invalidation is sticky. Feature off is a pause, not permanent revocation.
6. Pilot closeout: revoke test authorizations, review aggregate grant/revoke/deny results without copying private content, assess workload/incident risks, update governance record. Broader release requires new review/approval.

## Draft in-product notice requirements

Ajebo Fix Ltd should identify itself as controller where confirmed, publish verified privacy contact and notice, disclose identity fields to the other party, purpose of disclosure, limited scope, expiry, copying risk, retention and rights/contact channels. Recipient agrees to use the assessment only for stated purpose, not misrepresent as independent clearance, and not redistribute without authorization. Owner sees exact disclosure and recipient identity before confirmation. Provide a route for correction, rights requests and complaint to NDPC. Do not publish this draft as final policy until facts, contact and lawful bases are verified.

## Sources (official, reviewed 2 December 2026)

- Nigeria Data Protection Act 2023, sections 24, 27, 28, 29 and relevant rights/transfer provisions: https://ndpc.gov.ng/wp-content/uploads/2024/03/Nigeria_Data_Protection_Act_2023.pdf . Sections 24 and 28 directly checked; additional provisions require detailed legal review.
- NDPC General Application and Implementation Directive 2025, Articles 27–28: https://ndpc.gov.ng/wp-content/uploads/2025/03/NDP-ACT-GAID-2025-MARCH-20TH.pdf . Extracted official text reviewed, PDF screenshot unavailable.
- NDPC data-subject request information: https://forms.ndpc.gov.ng/dsar-request/

## Required decision record — not yet approved

- Accountable privacy reviewer / contact: pending.
- Lawful basis, notice and DPIA/residual-risk determination: pending.
- Retention, holds, backups and DSAR handling: pending.
- Known-account pilot enrollment and duration: proposed, pending.
- Production dark deployment approval and subsequent activation approval: separate, pending.
- Additional purchases: none authorized. No paid providers or Prince changes.
