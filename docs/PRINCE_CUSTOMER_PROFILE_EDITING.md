# Prince customer profile corrections

Scope: principal-only corrections on existing customer records in the dedicated live pilot. No ownership transfers, new jobs, financial updates, Aura transfers or operator contact access are introduced.

- Customer name correction retains the same customer ID.
- Optional primary/alternate phone, email, home and delivery addresses use the existing versioned field encryption. Contacts never appear in ordinary job views or financial documents.
- The contact release requires a principal to approve the actual contact privacy addendum through Workshop launch with their current password. Before saving, a principal must confirm the customer received the approved notice and provided or confirmed their contact information. Supply a notice covering workshop communication, agreed vehicle delivery, the actual lawful basis, retention, privacy rights and contact, hosting/processor safeguards and optional fields. Do not attest if these are not in place.
- Vehicle corrections retain the same vehicle, customer and job IDs. Make, model and year can be corrected immediately; expanded fields require the existing approved vehicle-details addendum and customer acknowledgement. Exact duplicate VINs and normalized plates are rejected. Odometer corrections affect the vehicle profile, not prior service visit readings.
- Each write is audited by actor/action/record ID, not raw private contact values. The contact read is audited; the page is private and non-cacheable. Concurrent edits are rejected rather than silently overwritten.
- Migration c5e7a1d9204f adds nullable encrypted contact columns and approval markers. It does not rewrite existing records.
