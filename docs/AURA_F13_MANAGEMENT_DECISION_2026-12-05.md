# Aura F13 — Management operating decision and database preflight follow-up

Date: 5 December 2026 (WAT)
Related: PR #371; AURA_F13_CONTROLLED_RELEASE_GATE.md; AURA_F13_RELEASE_PREFLIGHT_2026-12-05.md; AURA_F13_RECOVERY_EVIDENCE_2026-12-03.md.
Status: internal operating direction accepted by founder; production release HOLD.

## Accepted internal operating direction

Following the founder's instruction to proceed with the proposed operating policy, record the following internal management decisions. This is not legal signoff, a statutory DPO appointment, authorization to process new real-user data, or permission to merge/deploy.

- Ajebo Fix Ltd management is accountable; Stephen (founder) is the internal accountable management owner. Interim proposed monitored business privacy contact: ajebofix@gmail.com. Confirm mailbox monitoring and controller disclosure before publication.
- Qualified privacy/security reviewer to be designated; confirm applicable controller/processor, DPO and registration obligations, lawful bases, transparency, DPIA and international transfer safeguards before real-user activation. No conclusion of legal compliance.
- Private-by-default, owner-initiated, recipient-bound, actively opted-in sharing only. No anonymous links or full record export; preserve adverse findings, limitations and disclosure traceability. Grant expiry/revocation does not retract copies already made.
- First pilot limited to 2–4 known, consenting existing accounts verified privately. Select 24-hour grant duration operationally; no general enrollment or Prince pilot participants. No IDs or personal records in repository.
- Retention review checkpoints: enrollment metadata at 7 days after expiry/consumption; terminal snapshots at 30 days; grant/audit ledger at 90 days. These are review periods, not automatic deletion deadlines. Retention apply remains disabled; no purge or scheduler. Assess disputes, holds, rights requests and backup lifecycle before any deletion.
- Recovery operating target: daily encrypted database backups initially, mandatory fresh backup before major migrations, weekly independent encrypted copy where existing media permits, monthly restore drill and before high-risk migration, integrity verification each backup, and runbook review after material change. These are intended targets, not a claim that automation, media or recurring execution already exists. No additional hosting purchase.

Proposed privacy and data control centre is a follow-on roadmap concept, not a change to F13 or approved activation of new endpoints.

## CI and production follow-up

The documentation-only head 0620ed453cd6ac07b664afd71b5024a3953c4136 now has 31/31 returned pull-request workflows completed successfully, including F13 sharing, browser and PostgreSQL. PR #371 remains draft, open, mergeable and unmerged. The new record must receive exact-head checks before merge.

Read-only production Railway follow-up:
- Core app, PostgreSQL and Redis online, one running replica each, no pending work. PostgreSQL deployment SUCCESS; no recent failed PostgreSQL deployment within the checked 48-hour window. It still reports one active warning and zero critical notifications.
- PostgreSQL 48-hour metrics (2881 samples per measurement): maximum CPU usage approximately 0.00118 CPU against reported 8 CPU limit; maximum memory approximately 0.085 GB against 8 GB limit; disk usage approximately 0.232 GB on configured 5000 MB volume. No indication of memory, CPU or disk-capacity pressure in these samples. This is not a connection, corruption or database correctness test.
- No configured observability monitors returned. Bounded deploy-log view 3–5 Dec returned 30 entries including six checkpoint messages and two FATAL role-not-found messages on 3 Dec. The latter match a local Windows-account style role, consistent with the prior pg_isready invocations without explicit database user. The readiness probe can elicit an unsuccessful login while still reporting the database accepts connections. This is a plausible explanation for those two log messages, not proof they caused the unresolved dashboard warning. No role names, raw logs, credentials or user data copied here.
- Exact active warning text is not provided by the environment status API. Existing dashboard browser connection was located but inspection timed out. Do not dismiss, restart or modify the database based on conjecture. Obtain the warning details from the production PostgreSQL service notification and assess any release impact; explicit authorized-user database connectivity check through the existing private SSH tunnel remains required before migration.
- Diagnostic VIN cron last run failed; vehicle inspection offline; temporary maintenance smoke runner crashed. Existing auxiliary issues remain; assess their F13 dependency/impact separately. No repair, service restart, deletion, warning acknowledgement or configuration change performed.

## Release hold and recovery checklist

Before separately authorized production dark deployment:
1. Inspect exact PostgreSQL warning, determine cause and disposition; confirm ancillary dependency impact.
2. Verify exact-head CI, staging synthetic evidence, migration and disabled flag settings, logging controls and rollback plan.
3. Owner mounts existing encrypted VeraCrypt vault locally, brings up the private SSH tunnel, and creates a fresh dated pg_dump custom archive directly inside vault; explicit database user/database on readiness probe; verify exit status, file size, archive list, SHA-256 and protected restore readiness. No credentials in chat or GitHub. Re-run isolated test restore as needed, stop the isolated server, unmount vault. Preserve 3 Dec recovery evidence; no overwrite of prior backup. Independently stored encrypted copy and lifecycle remain pending.
4. Confirm privacy/security reviewer, lawful bases, cross-border safeguards, DPIA residual risk, notice, rights/incident handling and logging verification prior to real-user activation. Confirm decision record and dark-deploy authorization separately; deployment is not activation.

No production merge, deployment, activation, data deletion, new paid infrastructure, or Prince changes were authorized or performed in this follow-up.

## Dashboard verification follow-up — 5 December 2026

The production PostgreSQL Deployments view was opened successfully in the founder's existing Railway browser session. It showed an active successful deployment and Online service. Both Project and All notification filters were inspected: the project lists four unresolved deployment crash notices (diagnostic VIN, temporary maintenance smoke, and two vehicle-inspection notices), and the All filter additionally lists a workspace usage alert. No PostgreSQL notification appeared in either active list. A fresh PostgreSQL-only environment status API read still returned warningCount=1, criticalCount=0, running=1/1, recentFailures=0 and no pending work. This is a discrepancy between the API warning count and displayed notification list, not a confirmed database fault or a confirmed resolved warning. No restart, acknowledgement, configuration change, or billing action was taken. Continue non-mutating release preparation; document the discrepancy and recheck database connectivity and health immediately before any separately approved migration. Escalate to Railway support if the warning persists without actionable details or if connectivity/health degrades.
