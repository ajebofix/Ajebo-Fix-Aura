"""Technical handoff only. No Billing credentials or financial authority."""
from services.billing_treatment_proposal import validate_proposal, proposal_digest

def build_handoff(proposal, *, assessment_id, owner_id, vehicle_id, allowed_finding_ids):
    """Caller must independently authorize current ownership and advisor access."""
    if (proposal.assessment_id, proposal.owner_id, proposal.vehicle_id) != (assessment_id, owner_id, vehicle_id):
        raise ValueError("Proposal context mismatch")
    clean = validate_proposal(proposal.payload, allowed_finding_ids=allowed_finding_ids)
    if clean["assessment_id"] != assessment_id or clean["revision"] != proposal.revision:
        raise ValueError("Proposal source mismatch")
    if proposal_digest(clean) != proposal.digest:
        raise ValueError("Proposal integrity mismatch")
    return {"schema_version": 1, "proposal_id": proposal.id,
            "assessment_id": assessment_id, "revision": proposal.revision,
            "owner_id": owner_id, "vehicle_id": vehicle_id,
            "digest": proposal.digest, "options": clean["options"]}
