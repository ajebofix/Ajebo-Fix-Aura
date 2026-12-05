# Aura F13 — Release preflight and management decision addendum

Date: 5 December 2026 (WAT)
Status: DRAFT / HOLD — no production merge, deployment, activation, deletion, purchase or compliance approval.
Related: PR #371; AURA_F13_CONTROLLED_RELEASE_GATE.md; AURA_F13_RECOVERY_EVIDENCE_2026-12-03.md.
Scope: F13 owner-controlled sharing only. Prince pilot excluded.

## Read-only preflight

| Gate | Evidence | Status |
|---|---|---|
| PR | #371 draft, open, mergeable; reviewed head febc83c5824a8fb9c0bf2728f6a926311e3a1869, base cee81a638f2e5197e680983605a89553fcfc515e | 31/31 returned workflows successful at reviewed head, including F13 PostgreSQL, browser and sharing; rerun/check exact final head before merge |
| Source parity | Reviewed head differs from canonical 4ae7486401e04d63691391bf84e22c6d1e224898 only by recovery documentation; isolated staging 667775af7c91134ffb66111fe9d746d584c7f965 adds synthetic seed script to canonical | No application-code drift identified in comparisons |
| Staging | Successful deployment f92c1394-d1a4-4165-84a2-8129734445a0; app and PostgreSQL online, no reported issues | Pass for observed health; preserve synthetic-only scope |
| Production | F12 cee81a6; app deployment ef8a97a8-edbf-4a20-a7a8-e15f039f13ba; app, PostgreSQL and Redis online | PostgreSQL has one unresolved dashboard warning; investigate before release, no health blanket assurance |
| Auxiliary production services | Diagnostic VIN cron failed/crashed; vehicle inspection offline; temporary maintenance smoke runner crashed | Existing reported issues; assess dependency and release impact without restarting or repairing outside scope |
| Flags | Production names for sharing, pilot and retention apply not present; inspected source defaults false; REDIS_URL name exists | Feature off; Redis usage/health and disabled routes must be confirmed after approved deployment; secret values not retrieved |
| Logging | Railway tracing reported disabled; inspected sharing routes read credentials from form with no explicit body logging identified in those routes | Not proof of absence throughout middleware, access logs or third parties. Verify synthetic credential nonappearance and config before activation |
| Database recovery | 3 Dec owner-run custom archive, archive list, SHA-256 comparison, isolated restore and query verification passed; isolated server stopped and vault unmounted | Recovery drill complete; refresh encrypted backup immediately before approved migration; verify checksum and isolated restore readiness |
| Native backup inventory | Production PostgreSQL volume returned no Railway backups and no schedules | No native safety net evidenced; do not create paid infrastructure; arrange independent encrypted copy under owner-controlled handling |
| Staged Railway changes | No pending staged patches observed | No environment change performed |

The PostgreSQL deployment-log sample included checkpoints, connection interruptions and other warnings/errors. It does not identify the exact active dashboard warning or demonstrate a database incident. Obtain the warning details and demonstrate acceptable connectivity before release. No production rows, credentials or raw logs are recorded here.

Recovery coverage is a database-level logical archive, not a full application disaster recovery guarantee. External objects/files, deployment settings, secrets, database-wide roles/ownership/grants and independent backup media need separate recovery assessment. The tested restore deliberately omitted source ownership and privileges. Reconcile archive timing and comparison evidence, document lifecycle of the local test cluster and failed partial archive attempts, and retain a second independent encrypted copy if available with no new spending. No deletion or copying is authorized by this record. No customer row counts, actual account identifiers, credentials, codes, or production content belong in GitHub.

## Management decision proposals — not yet approved

1. Ajebo Fix Ltd management remains accountable. Designate the founder as internal accountable management owner if accepted, approve a monitored business privacy contact, and designate a qualified privacy/security reviewer; check whether formal DPO designation or registration applies. Do not infer this from company size alone.
2. Limit real-user pilot to 2–4 privately identified, existing, known consenting accounts, independently verify known identities before allowlisting, and select 24-hour access per grant. No public enrollment, public links, raw evidence, exports or expansion. The 24-hour choice is an operational restriction, not a new technical enforcement claim. No personal data or IDs in repository records. Do not enroll Prince.
3. Adopt retention REVIEW checkpoints only: enrollment metadata 7 days after expiry/consumption; terminal snapshot minimization review at 30 days; grant/audit review at 90 days after terminal state. These are proposed pilot policies, not legal requirements; consider necessity, rights requests, disputes, preservation holds, backup lifecycle, and implementation coverage before action. Retention apply stays off, no purge or scheduler.
4. Confirm per-activity lawful basis and data-subject transparency; owner initiative and recipient opt-in are controls, not a blanket lawful basis for every subject. Confirm qualified DPIA review, residual risk disposition and any prior consultation obligation before real-user processing. Review complaint/rights process, processor agreements and transfer records. No compliance declaration or public policy publication by this document.

## Cross-border checkpoint

Existing production and isolated staging app/database regions are reported as us-west2 (California, United States; Railway region documentation). Confirm actual processing locations including volumes, snapshots, telemetry, support, subprocessors, external object handling and backup replicas; the region field alone is not a complete transfer map. Review applicable Railway DPA, contracting entity, scope and subprocessors, and document lawful international transfer grounds and necessary safeguards under Nigeria Data Protection Act sections 41–43 with qualified reviewer. Railway's published GDPR DPA alone is not evidence of an approved Nigerian transfer basis. Before real-user sharing, record determination, residual risks and any required NDPC consultation. No change to existing hosting is authorized.

## Draft contextual notice (for reviewer, not publication)

Owner: You are authorizing the identified recipient to view a dated, limited vehicle assessment for the stated buyer/mechanic purpose. The preview shows the disclosed fields and recipient identity. Findings may be incomplete, disputed or outdated and are not an independent inspection or roadworthiness certificate. Access expires and can be revoked; information already copied cannot be recalled.

Recipient: By opting in you permit your account email to be shown to the owner for the intended exchange. Use the information only for the stated purpose; do not redistribute or misrepresent it. Check the assessment date, limitations, missing evidence and adverse findings; undertake an independent inspection when necessary. For correction, privacy rights or concerns contact the approved, monitored privacy channel. Link the verified controller notice, including lawful bases, recipients, transfers, retention and complaint routes, before enabling any real account.

## Draft operator handling

- Rights requests: record time and type privately; authenticate proportionately without asking for passwords or access codes; acknowledge internally within one business day as an operational target; route to reviewer for legal deadline and scope; protect others' data, preserve relevant holds, document disposition, and communicate securely. Correct canonical records through approved workflow; stale grants must be revoked/re-evaluated rather than silently rewriting evidence.
- Incident: disable sharing if unauthorized access, exposed codes/body logging, misleading disclosure or regression is suspected; preserve minimal necessary evidence; alert accountable owner/reviewer immediately, aim for initial triage within 24 hours, assess applicable notification requirements/deadlines and affected-person communication with qualified reviewer; do not wait for full root-cause analysis to escalate. No incident details or personal records in public tickets.
- Pilot closeout: revoke grants before removing allowlist entries; assess aggregate outcomes privately; review adverse events, unresolved risks and retention holds; no re-add or broader release without new approval. Disable alone pauses rather than revokes grants.

## Next release checkpoints

- Resolve or explicitly assess PostgreSQL warning and dependencies; verify exact final-head CI, migration plan and staged synthetic acceptance; refresh encrypted production archive immediately before any migration and confirm recovery procedure. Confirm no secret-bearing logging. Record deployment and rollback plan.
- Management must explicitly approve a separate dark deployment (merge may auto-deploy). Keep sharing and retention apply absent/false, validate migration revision f13d2a8c4e65, existing app workflows, PostgreSQL/Redis and disabled sharing denials. Prefer feature-off/additive-schema rollback; no destructive downgrade against nonempty sharing history.
- Real-user activation remains a separate approval after privacy/security signoff, identity and pilot eligibility checks, verification of controls and a documented stop procedure. Do not enable retention apply as part of activation.

## Official references for qualified review

- Nigeria Data Protection Act 2023: https://ndpc.gov.ng/wp-content/uploads/2024/03/Nigeria_Data_Protection_Act_2023.pdf
- NDPC GAID 2025: https://ndpc.gov.ng/wp-content/uploads/2025/03/NDP-ACT-GAID-2025-MARCH-20TH.pdf
- NDPC rights request information: https://forms.ndpc.gov.ng/dsar-request/
- Railway regions, DPA and security documentation: https://docs.railway.com/reference/regions ; https://railway.com/legal/dpa ; https://docs.railway.com/reference/security

No production deployment, activation, deletion, new paid infrastructure, or Prince work took place during this preflight.
