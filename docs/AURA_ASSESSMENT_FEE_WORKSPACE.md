# Assessment fee workspace

The assessment billing button posts the selected consultation to Aura. The signed
`open_assessment` request resolves the client and VIN, provisions a private
vehicle binding if necessary and recovers the invoice ID after a lost reply.
It never creates a job, invoice or payment. The ordinary vehicle register remains
available under the repair estimate section.

The advisor confirms the amount already received in NGN, payment date in Lagos,
method and optional transaction reference. For a new fee the amount is the
full VAT-inclusive invoice total. For an explicitly linked issued invoice,
a partial payment up to the outstanding balance is allowed. If the fee already
has an unlinked invoice, use **Already have an assessment invoice?** before
recording. Aura never picks an arbitrary invoice by date, vehicle or price.

## Rollout

1. Use an isolated Billing database with the existing Billing routines, triggers
   and publication grant tables. Install `integrations/billing_edge/aura_assessment_fee.sql`
   as the database owner. Run `test_assessment_fee.sql` only on a disposable,
   empty Billing fixture with the specified synthetic admin, default settings
   and VAT initially disabled. The test rolls back its changes.
2. As the Billing database administrator, pair the verified active Aura advisor
   ID with their verified Billing admin UUID in `aura_assessment_advisors`.
   Verify each pairing before enabling it and remove it when access ends.
   The service-only transaction resolves the signed advisor ID against that
   read-only mapping and checks the native admin role. No per-vehicle
   configuration is needed.
3. Deploy `integrations/billing_edge/live_index.ts` as the entry point of
   `aura-billing-bridge`. Retain its signature and nonce verification. For an
   isolated staging deployment pin the signing public key URL to the matching
   isolated Aura environment. Keep production and staging separate.
4. Release the Aura changes with the existing signed bridge enabled
   (`AURA_BILLING_CLIENT_VIEW_ENABLED=true` and the matching pinned
   `AURA_BILLING_BRIDGE_URL`). Aura already has the consultation reference
   table. Verify with a synthetic scheduled consultation, including a second
   open, repeated submission, lost reply and invalid ownership. Run the Aura
   tests in `tests/test_assessment_fee_workspace.py` and the Billing suites.
5. To disable new transactions remove the staff mapping or revert the Edge
   and Aura code. Retain the references and financial history.

## Boundaries

- A single active owner and exact VIN are required. Existing grants must match
  the vehicle, owner and client. With no grant, the resolver checks a known
  owner binding or a unique normalized Nigerian phone number against the
  vehicle's client. A phone match alone cannot attach a new VIN to an existing
  client without a prior binding. The name must also agree in this case.
  Ambiguous, conflicting and revoked links stop for review.
- New bindings have `published=false`. Client publication, receipts, email
  and repair authorization remain separate decisions.
- `record_assessment` serializes by owner, VIN and consultation. Native Billing
  creates its job, invoice and payment in one transaction and checks the
  current balance. A unique reference per consultation in Billing allows a
  retry after a network or Aura commit failure. Aura stores only the invoice
  reference. The confirmed state requires the native paid invoice and its
  recorded payments.
- If a result is uncertain, reopen the same workspace before retrying.
  A stale balance or mismatched invoice blocks the submission. A nonempty
  transaction reference already used in Billing is rejected.
