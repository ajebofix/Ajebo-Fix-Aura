# Aura core staging acceptance

Use fictional vehicles and separate advisor and owner sessions. Do not copy production records, contact a customer, create a real charge, or email a document in this rehearsal. Keep the unlicensed 3D asset and the separate pilots outside the test.

## Staff walkthrough

1. Open Advisor Consultations and continue the fictional assessment. Find the checklist, findings, client report and Billing without a direct deep link or developer instructions.
2. On an iPhone, capture or select a generic photo. Confirm private storage, save the finding, leave the assessment and reopen it. Retrieve the image, then test a short clip separately. A visible picker or preview is not sufficient.
3. Save one private finding and one approved finding. Preview the report, explicitly enable the owner link, sign in as the fictional owner and use the vehicle’s Reports button. Confirm the preliminary label and that private evidence is absent. Repeat with a finalized report and PDF. A different owner must not see the report.
4. Use the linked Billing handoff twice and confirm it returns the same job. Confirm the assessment fee and repair estimate are separate. In a disconnected Billing test environment only, verify the owner sees published estimate, invoice and receipt status and never sees drafts.
5. Record a client-approved treatment scope, actual work, post-repair result and next action. Confirm the timeline makes the distinction between reported, observed and verified information. Keep any Rina suggestion a draft until the advisor accepts it.

## Acceptance gates

- Hosted staging must use its own database and evidence storage before exercising uploads. Local app tests use synthetic storage and do not prove the hosted configuration works.
- A mobile browser viewport tests layout and navigation, not actual iPhone camera selection or interrupted network recovery.
- Do not infer a paid balance, a current service job, or manufacturer-confirmed VIN data from a missing or ambiguous field.
- Record the deployed commit, environment, test date, and any unverified steps. Do not deploy to production from this checklist.
