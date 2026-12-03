# Aura F13 — Owner-operated PostgreSQL recovery evidence

**Date:** 3 December 2026 (WAT, UTC+1). **Scope:** Aura production PostgreSQL only; no production migration, feature activation, redeployment, or Prince/staging modification.

## Observed evidence

Owner-operated Windows terminal screenshots establish the following:

- Production PostgreSQL 18.6 authenticated over a registered dedicated SSH identity and loopback SSH tunnel. Local PostgreSQL tooling 18.7. Production database reported 19 MB before export.
- A standard 5 GiB AES VeraCrypt file container was created and mounted, with 4.98 GiB free before export. No production archive was intentionally written outside the mounted encrypted container.
- Custom archive export completed successfully after a transient SSH connection interruption was resolved by starting a fresh tunnel. `pg_dump` exit status 0. Archive basename `aura-prod-20261203-161919.dump`, timestamp embedded in local filename 2026-12-03 16:19:19 WAT (15:19:19 UTC), size 2,153,989 bytes.
- `pg_restore --list` completed successfully; SHA-256 sidecar created in encrypted storage. The actual digest is retained privately by the owner and was not displayed in the supplied evidence; the checksum comparison passed as a prerequisite to the restore procedure.
- A separate password-authenticated PostgreSQL 18 cluster was initialized on the encrypted container and bound to loopback on port 25432. The restore script verified the data directory before creating the empty test database. No application was launched against restored real data.
- `pg_restore --single-transaction --exit-on-error --no-owner --no-privileges --no-tablespaces` completed with exit status 0, evidenced by guarded success output. The restore intentionally does not test production ownership, grants or tablespace placement.
- Read-only post-restore validation succeeded: the isolated database identity, Alembic revision (redacted), 62 public tables, 790 public-schema constraints, and aggregate counts for users, vehicles and assessments were queried successfully. Small record counts are not reproduced here. Exact archive-to-restored count comparison not yet evidenced.
- The isolated server stopped cleanly (`server stopped`). Subsequent owner screenshots confirm the VeraCrypt drive was unmounted and the encrypted 5 GiB container file remained present. Secure removal of the stopped test cluster has not yet been confirmed. Actual command-only restore elapsed time was not measured; do not infer it from screenshot times.

## Status and remaining safeguards

**Encrypted logical production database backup and isolated restoration: demonstrated.** Keep archive and checksum private. Vault unmount is confirmed. Privately compare key table counts with the archive during the next recovery maintenance window, and arrange approved retention/removal of the isolated cluster. No need to remount solely to demonstrate unmount. Consider a second encrypted copy on separate physical media when available. A logical database dump does not include external object storage, role passwords, application secrets or encryption keys; those recovery requirements remain separate. This is not evidence of full-system disaster recovery.

No new paid service or plan upgrade was authorized or requested for this exercise; ordinary service usage may still be billable. No production release, merge, migration, or pilot activation is approved by this record. Separate privacy governance and explicit owner release decision remain required, along with fresh preflight/backups as appropriate. See `AURA_F13_LOCAL_DATABASE_RECOVERY.md` for the operational runbook.
