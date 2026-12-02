# Aura F13 — Local database recovery gate

2 December 2026. Operational procedure, not evidence of a completed backup.
Scope: production Aura PostgreSQL only, not Prince or staging. No additional hosting purchase or plan upgrade authorized.

## Confirmed baseline

- Restricted pilot canonical 4ae7486: 31/31 returned CI workflows succeeded.
- Isolated staging 667775a, deployment f92c1394-d1a4-4165-84a2-8129734445a0: SUCCESS, app and PG online, no reported issues. Configured predeployment gate succeeded; individual log lines not independently inspected.
- Production app remains F12 cee81a6; PG/Redis online, PG one warning at last status check. Railway reports zero volume backups and no backup schedule. Independent backups unknown.
- Railway connector cannot run arbitrary shell commands against the live database. Do not use a fork, new volume, paid backup, public endpoint or paid sandbox to bypass this constraint. No production credentials or database rows retrieved.

## Preferred path: owner-operated encrypted local logical backup

Railway's official CLI supports an SSH-only database tunnel: https://docs.railway.com/cli/connect . Its backup guide documents pg_dump custom archives and restore drills: https://railway.com/guides/postgres-backups-restores . Public TCP proxy incurs network egress. Avoid creating or using public database access for this procedure. SSH tunneling does not require a new resource or plan upgrade, but existing resource usage may still be billable; do not guarantee zero incremental usage charges.

Prerequisites:
- Owner's trusted Windows workstation, current Railway CLI, PostgreSQL client tools at least the production server major version, sufficient space on an encrypted local drive or encrypted container. No synchronized folder (OneDrive, Google Drive), repo, chat upload, or shared account.
- Verify Railway login, project cooperative-prosperity, production environment, service Postgres, not the isolated staging or Prince project. Inspect dashboard/CLI status before opening tunnel. Never paste password or full connection URL into chat, issue, shell history or screenshot. Keep tunnel output private.
- Confirm database size, server version, disk space and existing cost constraints privately; postpone if the owner cannot accept ordinary resource use. No new public endpoint or service.

Terminal 1, PowerShell, after linking and confirming correct Railway project:
```powershell
railway status
railway connect Postgres --environment production --tunnel-only --port 15432
```
Leave this terminal running. Use the printed database/user and password privately. If the CLI does not support these flags, do not fall back to exposing public access; update CLI or stop.

Terminal 2, PowerShell:
```powershell
pg_dump --version
pg_restore --version
psql -h 127.0.0.1 -p 15432 -U postgres -d railway -W -c "SHOW server_version;"
```
Use the actual database/user if they differ. Use matching or newer pg_dump. Confirm destination is an already encrypted, non-synchronized local path. Example path below must be adjusted privately; do not write to an unencrypted directory.

```powershell
$dir = 'D:\Aura-Private-Backups'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$dump = Join-Path $dir ("aura-production-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".dump")
pg_dump -h 127.0.0.1 -p 15432 -U postgres -d railway -W --format=custom --no-owner --no-acl --lock-wait-timeout=10s --file="$dump"
if ($LASTEXITCODE -ne 0 -or !(Test-Path $dump) -or (Get-Item $dump).Length -eq 0) { throw "Backup failed; do not migrate" }
pg_restore --list "$dump" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Archive catalog check failed; do not migrate" }
Get-FileHash -Algorithm SHA256 "$dump"
Get-Item "$dump" | Select-Object Name, Length, LastWriteTimeUtc
```
The password prompt is local and not echoed. Archive catalog and checksum are useful integrity checks, not proof of restorability. Close the tunnel after the dump. Do not print the archive contents or upload the archive.

## Recovery drill (no production restore)

Use a separately installed local PostgreSQL server of compatible major version on loopback only, on the encrypted disk, with no public exposure. Ensure the tunnel is closed and the target is explicitly local, never Railway. Create a unique empty local drill database using a local admin account, then pg_restore --exit-on-error --single-transaction --no-owner --no-acl into it. Verify schema, migration revision, constraints and privately compare key table counts to the captured backup context. No real rows in logs/screenshots. Do not restore against production or synthetic staging. Avoid any app launch with restored real data, emails or provider credentials. Record elapsed restore time, archive SHA256, bytes, UTC timestamp, source/target major versions, restore exit code and redacted migration revision; keep detailed verification private. A logical dump does not include external R2 objects, role passwords, environment variables or encryption keys; secure independent recovery of necessary config/keys and external evidence separately. No claim of complete disaster recovery from a DB dump alone.

After verification, securely remove the local drill database under approved procedure, retain encrypted archive according to approved recovery policy, restrict access to accountable operator. Before production migration take a sufficiently current backup, coordinate writes/maintenance window as appropriate, verify the PostgreSQL warning and recovery plan. Post-migration rollback must preserve additive schema and new writes; no blind destructive downgrade or restore over live records.

## Release decision

Pending owner-operated dump and successful isolated local restoration, or independently verified existing recoverable backup. Existing ordinary usage may incur charges, no new paid service authorized. Separate privacy governance and explicit dark-deployment approval remain outstanding. Record only non-secret evidence; no production merge or activation until gates met.
