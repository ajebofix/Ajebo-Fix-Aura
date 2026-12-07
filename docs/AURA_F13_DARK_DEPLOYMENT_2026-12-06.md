# Aura F13 — Production dark deployment evidence

Date: 6 December 2026 (WAT)
Status: DARK DEPLOYMENT PASSED platform startup/migration and non-mutating public smoke; actual sharing remains disabled; authenticated workflow regression and privacy activation gate remain outstanding.

## Authorization and exact source

Founder explicitly requested proceeding in response to the production-dark-deployment authorization question. Scope: merge PR #371 and run F13 migrations, keep sharing and retention apply disabled. No pilot activation, data deletion, new infrastructure purchase or Prince changes authorized.

- Fresh encrypted archive and isolated PostgreSQL 18 restoration/rehearsal passed (AURA_F13_MIGRATION_REHEARSAL_2026-12-06.md). Local isolated server clean shutdown was confirmed by operator screenshot; unmount requested, not independently confirmed.
- Exact approved PR head 7976e2eeaccfc9dd47e02158e25f79b2f7eeb799 differed from rehearsed 1f6954c0f224d82736ca1c3282df89da45f6e1e1 only by the evidence document. Original 31/31 workflows passed, then marked ready and refreshed workflows all passed (latest per unique workflow, 31/31, no failures).
- PR #371 merged successfully into main at 3e8092632cdc4213957b2419d3b9e50e7b44fa76; PR merge state confirmed.
- Before merge: core app, PostgreSQL, Redis online; no pending changes; production sharing and retention flag names absent, source default false; existing PostgreSQL one-warning API/UI discrepancy disclosed. No configuration changes.

## Railway production results

Deployment 9e72534e-ef69-445b-8f4b-47875769da8d, commit 3e8092632cdc4213957b2419d3b9e50e7b44fa76, SUCCESS, app online. Runtime migration logs show the complete four-revision upgrade f08b3c7d2e51 -> f13a7c4e9b21 -> f13b8d5e0c32 -> f13c9e6a1d43 -> f13d2a8c4e65, PostgreSQL transactional DDL and then successful Gunicorn startup (two workers). Exact runtime commit/environment/database identity independently logged. Bounded inspected app runtime logs had no error/critical/worker-failure matches. This is migration startup evidence, not an independent SQL query of current Alembic revision or schema.

Public GET smoke via browser and Railway HTTP logs:

| Path | HTTP | Observation |
|---|---:|---|
| /healthz | 200 | status ok, exact merge commit, PostgreSQL, evidence state ready, no evidence issues/warnings |
| /sharing/enroll | 404 | Sharing unavailable |
| /sharing/redeem | 404 | Sharing unavailable |
| /sharing/received | 404 | Sharing unavailable |
| /healthz (repeat) | 200 | live health rechecked |

No actual recipient IDs, credentials, ownership transfers or real record reads used. Post-deployment production variable names for sharing/pilot/retention apply still absent. Redis URL name exists; Redis service online, actual rate-limit configuration behavior not independently tested. No production flags mutated.

Final Railway core app/PG/Redis online, no staged/pending work. PG still reports the previously investigated one warning with no criticals or failed deployment; no dashboard corresponding warning identified. Existing diagnostic VIN and vehicle-inspection issues remain. The existing temporary maintenance smoke service that tracks main auto-deployed on merge as anticipated and crashed; no independent fix attempted, no production credential supplied to it. No new resources or plan changes performed; ordinary existing hosting usage may be billed.

## Release disposition

Dark deployment done; sharing and retention remain off. Before real-user activation: independently check production migration revision and validated constraints through existing private SSH read-only connection, and complete approved non-mutating authenticated owner/advisor workflow smoke with known consenting accounts (no test transfers on real records). Confirm qualified privacy/security reviewer, notice, lawful bases, transfer safeguards, DPIA residual risk, retention/rights/incident procedure and logging review; separate explicit pilot activation approval. Keep pilot narrowly scoped; no general release or automatic retention apply. Preserve both encrypted recovery archives; do not blindly downgrade or restore live database. Continue monitoring existing auxiliary incidents independently.

This documentation is recorded on the feature evidence branch, not main, to avoid unnecessary production redeployment. No personal records, secret values, raw logs or customer counts included.

## Post-deployment regression follow-up — 6 December 2026

Owner explicitly confirmed VeraCrypt vault unmounted after clean local test server shutdown. Fresh archive and earlier archive remain encrypted; independent second copy and eventual approved test-cluster lifecycle still outstanding. Production remained on exact successful deployment 9e72534e-ef69-445b-8f4b-47875769da8d, core app/PG/Redis online, no pending work, sharing/retention variable names absent. The prior PostgreSQL API warning and auxiliary incidents remain disclosed.

Non-mutating browser smoke: /auth/login rendered one sign-in form and password field; anonymous GET /cars/my-vehicles, /admin/dashboard and /stewardship/cars/2147483647/stewardship all redirected to /auth/login and rendered the form. The sentinel is not a real vehicle identifier from production records. Railway HTTP log sample independently confirms 302 on advisor and stewardship paths and 200 on sign-in. No credentials submitted, no user records viewed, no transfers or share mutations performed; bounded runtime sample contained no error/critical/traceback matches. These are anonymous authorization boundary checks, not authenticated owner/advisor workflow proof. Independent production read-only SQL revision/constraint check and authenticated smoke remain necessary before pilot activation. No feature switches changed, no main commit or redeployment triggered by this record.

## Independent production schema verification — 6 December 2026

Owner screenshot confirms successful authenticated private SSH loopback PostgreSQL query under explicit BEGIN READ ONLY / COMMIT: current_database railway; Alembic revision f13d2a8c4e65; all three expected F13 tables present; both named stewardship constraints present and validated. This independently corroborates startup migration logs. No client rows, credentials, or raw screenshot recorded. Production database schema verification passed; no mutation performed. Close owner SSH tunnel after the check. Remaining gates are non-mutating authenticated owner/advisor smoke and final privacy/security pilot review with separate activation authorization. No main branch change, deployment, feature flag activation, or additional paid resource in this documentation update.

## Authenticated administrator regression — 7 December 2026 (WAT)

Founder supplied screenshot of signed-in production Administrator dashboard; independent browser check confirmed dashboard, Administrator role, governance separation from ownership and advisor clinical scope, and working Advisor Console navigation with vehicle search available and no observed application error or sign-in redirect. Authenticated GET checks of /sharing/received, /sharing/enroll, and /sharing/redeem each rendered Sharing unavailable. No account or vehicle record was modified; no sharing action, provider query, credential change or feature activation was performed. No personal records or screenshot retained in repository evidence. Administrator console access is not proof of separate advisor-role access or owner workflow. Independent owner and advisor role smoke, qualified privacy/security review, and explicit pilot activation authorization remain outstanding. No main branch or production deployment change from this evidence update.

## Authenticated owner regression — 7 December 2026 (WAT)

Founder confirmed an authorized Owner session. Independent read-only browser smoke confirmed role-specific garage, health overview, assessment finalization label and supporting-evidence navigation, absence of Advisor Console navigation, My Vehicles and existing vehicle detail navigation, Vehicle Health Assessment report with issuance information, and Full Care History containing assessment/evidence/history context. No application error or sign-in redirect observed in these pages. The owner GET /admin/dashboard redirected to the owner dashboard with no Advisor Console heading. Authenticated GET /sharing/received, /sharing/enroll and /sharing/redeem all rendered Sharing unavailable. This is UI/navigation smoke, not exhaustive assessment provenance/content or authorization verification for every object. No record edits, sharing, provider queries, permission changes or real vehicle identifiers recorded. Browser returned to owner dashboard. Separate advisor-role smoke, privacy/security review and explicit pilot authorization remain outstanding. Evidence branch only; no main or production configuration change.

## Advisor role verification follow-up — 7 December 2026 (WAT)

The operator signed in again; the live Advisor Console rendered without an application error, but the browser showed Administrator role, not dedicated Advisor. This is repeat legacy professional-console smoke only; it is not independent dedicated advisor verification. Reviewed exact deployed source: `admin/utils.py` retains a legacy admin-only `advisor_required` guard, while `dashboard/routes.py` distinguishes `advisor` from `admin` and `docs/RINA_ADVISOR_WORKSPACE_IDENTITY.md` describes a dedicated advisor's narrower persisted-relationship vehicle scope. A separate authorized advisor session, if available, should be tested on its supported dashboard/vehicle workflows and appropriate denial boundaries; do not escalate roles, create accounts, alter assignments, or assume every legacy console function is supported for that role. If no dedicated advisor is deployed, record that limitation and defer its independent production smoke, with an explicit scope decision rather than a false pass. No production changes; sharing remains disabled. Privacy/security review and pilot authorization remain separate outstanding gates.

## Current professional identity and security pre-review — 7 December 2026 (WAT)

Founder confirmed Ajebo Fix Administrator is the only professional account he currently uses in Aura. Administrator/legacy advisor-console and Owner production smoke are completed; independent dedicated `advisor` production smoke is deferred (not passed) and must be revisited before onboarding or relying on that role. This is not a claim about every account in production; no account census, account creation or role modification performed. Separate future founder-facing experience is outside this F13 release. Pilot scope should remain existing verified owner/recipient accounts, not dedicated advisor rollout.

Read-only Railway recheck: exact existing deployment 9e72534e-ef69-445b-8f4b-47875769da8d SUCCESS, app/Postgres/Redis online, zero pending environment work; sharing/pilot/retention configuration names absent; `REDIS_URL` present, `RATE_LIMIT_STORAGE_URI` absent; edge tracing disabled. Existing PostgreSQL single warning and auxiliary failures remain unresolved, not reclassified. Source review at deployed commit: `app.py` uses rate-limit URI override then REDIS_URL then memory fallback; `security/rate_limits.py` warns if memory is used in production; sharing routes have account/IP limits on relevant credential operations, login and default-off gate. Bounded 168-line runtime sample showed no explicit error/critical/traceback, in-memory-rate-limit warning or known rate-storage error; 140 entries marked error by stream severity were INFO/WARNING/DEBUG messages, not evidence of 140 application errors. Configuration and logs support intended Redis use but do not prove multi-worker enforcement. Source review of sharing routes and service found no direct body/credential logging; app applies no-store, sharing no-referrer/noindex and restrictive CSP. Credentials handled in POST form body, not URL; record references in routes remain sensitive metadata. No active sharing exercised in production or raw logs published. Full deployed request-body capture exclusion and shared rate-limit behavior require synthetic staging verification or equivalent attestation. Privacy/security reviewer approval, verified contact, processor/transfer basis, DPIA and notice/rights/retention/incident handling remain open. Keep sharing/retention apply off; no main changes, paid resources or Prince changes.
