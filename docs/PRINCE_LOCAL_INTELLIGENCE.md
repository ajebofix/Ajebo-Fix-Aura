# Prince × Aura: local intelligence and session return

The live pilot now supports an authenticated, assignment-scoped job intelligence page. It reuses Aura's Rina deterministic event interpretation and manufacturer-first DTC definition lookup. This is a read-only local bridge, not the global Aura clinical handoff or a generative AI provider connection.

- Lists evidence coverage and source entry IDs, principal-confirmed work, pending reviews and unresolved statements. No unsupported diagnosis, health rating, maintenance interval, authorization or roadworthiness clearance is inferred.
- Extracts standard DTCs only from diagnostic finding entries, and displays definitions only if locally verified and not demo/mock. Unknown definitions remain unknown. No external provider requests or record creation.
- Uses the isolated Prince job, tenant and assignment authorization. No customer contact data, raw free-text entries, global vehicle records or clinical transfer. The clinical handoff remains locked in the live environment.
- Bounded latest 200 entries and up to 30 distinct codes. A truncated view is labeled.
- Expired browser sessions on recognized, released HTML pages redirect to sign-in, then to the intended internal page when allowed for the role. Unrelated routes, API calls, disabled gates and unauthorized records continue failing closed.

Full cross-workshop/global Aura vehicle linking, clinical projection and health scoring require a separate release with identity matching, customer notice and authorization, revocation handling and evidence validation.

## Phase 2 — longitudinal vehicle intelligence

Principal-only vehicle history is available from customer-linked vehicles and job intelligence. It joins only same-tenant jobs for the same vehicle and registered customer, and never joins global Aura cars or contacts. A repeat DTC requires two distinct visits, not duplicate text in one visit; confirmed work and unresolved/pending entries retain the source job. Historical follow-up indicators are not asserted as current faults. Approved visit odometer readings are read in chronological order (missing readings are not imputed); decreases prompt review, not an allegation of fraud. Limits: latest 100 visits, 2,000 entries and 100 repeating codes; truncation is disclosed. No automated service intervals, health score or diagnosis from incomplete data.

The clinical readiness panel distinguishes a present VIN from verified identity, workshop participation from specific sharing authorization, and reviewed closed jobs from actual clinical projection. Missing/incomplete information is explicitly shown. It never claims identity, consent or a destination connection, nor enables transfer. Before the separate central release, the central owner must verify the vehicle and active ownership independently, accept a versioned and purpose-specific consent notice, authorize limited reviewed evidence, and be able to withdraw. The receiver must enforce scoped authentication, replay protection, provenance and withdrawal propagation; until that is validated, no real customer data is sent, no global clinical record is created and the existing synthetic clinical route remains locked.

No new database or paid provider is needed for this local phase.

## Phase 3 — VIN decoder and consent-bound local preparation

The live vehicle intake and principal vehicle-edit screens now offer Aura's existing NHTSA vPIC VIN decoder. The lookup is deliberate: the staff member must attest customer authorization before sending only the normalized 17-character VIN to NHTSA. The provider's raw response, error messages, VIN and customer details are not echoed into the preview or logs. The preview is allowlisted to make, model, year, trim, engine model, fuel and body style. Applying it changes only form fields, never saves automatically, never changes plate/VIN/mileage/engine number and never creates global Aura records. Staff must check results against the physical vehicle. Non-US-market coverage may be incomplete; manual entry remains available. No mock results are used.

Principals may prepare a specific closed, reviewed job for future clinical sharing. A valid VIN recorded under the approved vehicle-details notice, closure, every entry reviewed, and at least one principal-confirmed work entry are required. The principal independently checks physical VIN and supporting current-owner documents and records a separate written authorization reference under the displayed versioned notice. The ledger binds the exact local identity and reviewed evidence to opaque keyed tokens, stores an internal authorization reference only, and records the actor, time and one-way withdrawal. Changed identity/evidence invalidates the preparation; it can still be withdrawn. The old fictional clinical handoff remains locked. No central transfer, global Car creation, health score, external AI, or automatic owner matching is performed. Central owner-side verification, authenticated destination, recipient authorization and withdrawal enforcement are still required before any data can be shared.

Migration d8e4a2b971c0 is additive; it adds the preparation ledger only and does not modify existing workshop records.
