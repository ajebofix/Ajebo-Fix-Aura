# Aura F13 — Fresh encrypted backup and PostgreSQL 18 migration rehearsal

Date: 5–6 December 2026 (WAT)
Scope: Aura production logical database backup, isolated owner-operated local restore and migration rehearsal; PR #371.
Status: BACKUP / RESTORE / SCHEMA REHEARSAL PASSED; production merge, migration and sharing not authorized by this record.

## Observed owner-operated evidence

- 5 Dec: existing encrypted VeraCrypt container mounted, approximately 4.90 GB free; authenticated PostgreSQL connection via private SSH tunnel to local port 15432 succeeded. Source database railway and Alembic revision f08b3c7d2e51 confirmed.
- Fresh custom archive aura-prod-20261205-232659.dump, 2,154,065 bytes, written directly inside the encrypted vault; pg_dump exited successfully, archive catalog read succeeded, SHA-256 sidecar generated. The earlier 3 Dec archive was retained.
- A distinct PostgreSQL 18 test cluster initialized inside the encrypted vault with SCRAM and loopback-only port 25432. SHA-256 comparison passed, data-directory identity verified, fresh local database created; pg_restore succeeded in a single transaction with exit-on-error, without source ownership, privileges or tablespaces. No production restore.
- Detached local Git worktree verified at exact reviewed commit 1f6954c0f224d82736ca1c3282df89da45f6e1e1; existing development branch preserved. 31/31 returned CI workflows passed at that commit, independently checked on GitHub. PR remains open, draft and unmerged.
- 6 Dec: standalone minimal Flask-Migrate runner (not Aura app bootstrap) verified local database name, local role, loopback address, port, encrypted data directory and baseline revision. It ran the repository migration environment and exact revision chain under PostgreSQL transactional DDL: f08b3c7d2e51 -> f13a7c4e9b21 -> f13b8d5e0c32 -> f13c9e6a1d43 -> f13d2a8c4e65.
- Final output: F13 MIGRATION REHEARSAL PASSED; final Alembic revision f13d2a8c4e65; all three F13 sharing/audit/enrollment tables present; both stewardship check constraints present and validated. No Aura app server, Rina provider, production credentials or real-user disclosure used in rehearsal. Production SSH listener absence was a prerequisite guard for runner execution.
- Local test PostgreSQL shutdown and VeraCrypt unmount pending owner confirmation as of this record. Retain archives and local test cluster encrypted; no deletion approved. Independent encrypted second copy remains outstanding.

Evidence is from operator-provided screenshots and independently queried GitHub CI. No screenshots, archive contents, credentials, hashes of credentials, customer rows, or small customer counts are copied into the repository.

## Interpretation and remaining gates

The current production-derived logical database snapshot successfully migrated from F12 to F13 on local PostgreSQL 18. This verifies actual migration execution and selected schema checks on that snapshot, not complete disaster recovery, live availability, full record-by-record reconciliation, or production end-to-end application validation. Restore omitted original owner/privilege mapping; external evidence objects, keys and configuration are separately scoped. Data created after the archive is not covered. Take an updated archive if material writes/time intervene before approved migration and coordinate maintenance window.

The previous Railway PostgreSQL API/UI warning discrepancy remains disclosed; app/PG/Redis last observed online. Recheck release-time connectivity, exact-head CI and service health. Main merge auto-deploys production and may trigger temporary main-tracking smoke service. Dark deployment still modifies stewardship functionality; verify existing workflows after deployment, never blindly downgrade or restore over live records.

Founder must separately authorize the production dark deployment (merge PR #371 to main and run F13 migrations with sharing and retention apply disabled). Real-user activation requires separate privacy/security review and approval; no automatic deletion or general rollout. No new paid resource, Prince changes or production deployment occurred during this rehearsal.
