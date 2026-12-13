"""Technical intake transport; no authority to approve or create estimates."""
import os
import uuid
from urllib.parse import urlparse
import requests
from services.billing_bridge_signing import sign_billing_request
from services.billing_client_bridge import BillingBridgeUnavailable, _normalise_vin

def submit_handoff(envelope, *, advisor_id, vin):
    if os.getenv("AURA_BILLING_PROPOSAL_INTAKE_ENABLED", "").lower() != "true":
        raise BillingBridgeUnavailable("Proposal intake disabled")
    endpoint = os.getenv("AURA_BILLING_BRIDGE_URL", "").strip()
    uri = urlparse(endpoint)
    if (uri.scheme != "https" or uri.hostname != "odtctmjhkcphyaozpcup.supabase.co"
        or uri.path != "/functions/v1/aura-billing-bridge" or uri.username
        or uri.password or uri.query or uri.fragment or uri.port not in (None,443)):
        raise BillingBridgeUnavailable("Invalid proposal gateway")
    vin = _normalise_vin(vin)
    if len(vin) != 17 or type(advisor_id) is not int or advisor_id <= 0:
        raise BillingBridgeUnavailable("Invalid proposal context")
    payload = {"action":"receive_treatment_proposal","car_id":envelope["vehicle_id"],
               "owner_user_id":envelope["owner_id"],"advisor_user_id":advisor_id,
               "vin":vin,"proposal":envelope}
    try:
        body, headers = sign_billing_request(payload)
        if len(body) > 100000:
            raise ValueError("Proposal too large")
        response = requests.post(endpoint,data=body,headers={**headers,
            "Content-Type":"application/json","Accept":"application/json"},
            timeout=(3.05,12),allow_redirects=False)
        response.raise_for_status()
        result = response.json()
        if (not isinstance(result,dict) or result.get("state") != "proposal_received"
            or result.get("digest") != envelope["digest"]
            or result.get("proposal_id") != envelope["proposal_id"]):
            raise ValueError("Unexpected intake acknowledgement")
        return str(uuid.UUID(result["inbox_id"]))
    except (requests.RequestException,ValueError,KeyError,TypeError) as exc:
        raise BillingBridgeUnavailable("Proposal intake unavailable") from exc
