import json
from unittest.mock import Mock
import pytest
from services.billing_client_bridge import BillingBridgeUnavailable
from services.billing_proposal_transport import submit_handoff

@pytest.fixture
def context(monkeypatch):
    monkeypatch.setenv("SECRET_KEY","synthetic-test-only")
    monkeypatch.setenv("AURA_BILLING_PROPOSAL_INTAKE_ENABLED","true")
    monkeypatch.setenv("AURA_BILLING_BRIDGE_URL","https://odtctmjhkcphyaozpcup.supabase.co/functions/v1/aura-billing-bridge")
    envelope={"vehicle_id":1,"owner_id":2,"proposal_id":3,"digest":"a"*64}
    response=Mock()
    response.json.return_value={"state":"proposal_received","proposal_id":3,"digest":"a"*64,"inbox_id":"12345678-1234-1234-1234-123456789abc"}
    post=Mock(return_value=response)
    monkeypatch.setattr("services.billing_proposal_transport.requests.post",post)
    return envelope,post,response

def test_signed_transport(context):
    envelope,post,_=context
    assert submit_handoff(envelope,advisor_id=4,vin="JTHBE1BL0D5000001")=="12345678-1234-1234-1234-123456789abc"
    kwargs=post.call_args.kwargs
    assert kwargs["allow_redirects"] is False
    assert kwargs["headers"]["X-Aura-Signature"]
    assert json.loads(kwargs["data"])["proposal"]==envelope

def test_wrong_digest(context):
    envelope,_,response=context
    response.json.return_value["digest"]="b"*64
    with pytest.raises(BillingBridgeUnavailable):
        submit_handoff(envelope,advisor_id=4,vin="JTHBE1BL0D5000001")

def test_disabled(context,monkeypatch):
    envelope,post,_=context
    monkeypatch.delenv("AURA_BILLING_PROPOSAL_INTAKE_ENABLED")
    with pytest.raises(BillingBridgeUnavailable):
        submit_handoff(envelope,advisor_id=4,vin="JTHBE1BL0D5000001")
    post.assert_not_called()
