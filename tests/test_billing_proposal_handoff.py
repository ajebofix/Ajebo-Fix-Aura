from types import SimpleNamespace
import pytest
from services.billing_treatment_proposal import proposal_digest
from services.billing_proposal_handoff import build_handoff

@pytest.fixture
def proposal():
    payload = {"assessment_id":1,"revision":1,"options":[{"code":"A","title":"Steering",
        "items":[{"finding_id":2,"category":"labour","priority":"essential","description":"Inspect steering"}]}]}
    return SimpleNamespace(id=7, assessment_id=1, revision=1, owner_id=3, vehicle_id=4,
                           payload=payload, digest=proposal_digest(payload))

def handoff(proposal, **changes):
    context = dict(assessment_id=1, owner_id=3, vehicle_id=4, allowed_finding_ids={2})
    context.update(changes)
    return build_handoff(proposal, **context)

def test_valid_handoff(proposal):
    result = handoff(proposal)
    assert result["proposal_id"] == 7
    assert result["digest"] == proposal.digest
    assert set(result) == {"schema_version","proposal_id","assessment_id","revision","owner_id","vehicle_id","digest","options"}

@pytest.mark.parametrize("field", ["assessment_id","owner_id","vehicle_id"])
def test_wrong_context(proposal, field):
    with pytest.raises(ValueError):
        handoff(proposal, **{field:99})

def test_tampered_scope(proposal):
    proposal.payload["options"][0]["title"] = "Changed"
    with pytest.raises(ValueError, match="integrity"):
        handoff(proposal)

def test_revoked_finding(proposal):
    with pytest.raises(ValueError):
        handoff(proposal, allowed_finding_ids=set())

def test_wrong_revision(proposal):
    proposal.revision = 2
    with pytest.raises(ValueError, match="source"):
        handoff(proposal)
