# Aura → Billing draft estimate contract

Status: proposed; not enabled or deployed. Audited 2026-12-13.

Billing remains independently usable and financially authoritative. Existing gateway v14 supports inventory, preview, issue and publication; no draft creation action exists. Do not change those operations in this increment.

## Native operations verified

`create_billing_job(p_payload jsonb)` and `generate_billing_estimate_from_job(p_job_id uuid)` both require `billing_is_admin()`, which checks `user_roles` against `auth.uid()`. They use `auth.uid()` for creator attribution. The first allocates native job/SOW numbers and captures prior account context; the second allocates an estimate number, snapshots options and applies native VAT and adjustment calculations. Do not spoof JWT claims, use arbitrary creator UUIDs, bypass these functions or grant Aura advisors Billing admin privileges.

## Proposed authorization boundary

Aura submits a signed technical proposal, not a financial document. A separately authenticated Billing administrator reviews and authorizes it using their own Billing session. Recheck active owner/vehicle mapping and VIN at acceptance. A revoked mapping or unauthorized actor must fail closed. No automatic issue, publication, email, invoice, receipt or payment.

## Transaction contract

Use a stable source request identifier bound to deployment/tenant, assessment revision, owner, vehicle and treatment option set. Persist a canonical payload digest and unique request key. Under one database transaction, lock the request, verify actor and mapping, invoke native job and estimate functions, record resulting native IDs and audit attribution. Identical retries return original IDs; changed payload under same key conflicts. Roll back all writes on failure. Never overwrite an existing commercial job or estimate silently. Revisions require separate review. Technical proposal contains bounded descriptions, finding references, categories (parts/labour/subcontracted/logistics), priority and alternative options; no price, discount, tax or payment instructions. Any unpriced placeholder must remain explicitly unpriced in the review UI and cannot be issued until priced and reviewed. Verify the native option schema and issue guards before implementation.

## Release tests

Synthetic isolated PostgreSQL only: unauthorized actor, revoked/mismatched owner/VIN, concurrent retries, changed payload, failure rollback, native numbering, prior balance not added to job total, alternative options, no publication or payment side effects, no client visibility before explicit publication, standalone Billing regression. Verify draft sharing/token access independently. Separate staging signing keys from production. No new paid branch without approval. No production deployment or migration until explicit release approval.
