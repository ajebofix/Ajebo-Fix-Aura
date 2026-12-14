"""Synthetic signed Billing responses. No connection to real vehicles or money."""
import json
import re
from uuid import uuid4

import pytest
import requests

from extensions import db
from models import CarOwnership
from models_professional_assessment import ConsultationBillingReference
from test_assessment_draft_persistence import _login, _csrf
from test_assessment_lifecycle import _create_context
from test_billing_client_bridge import _configure, FakeResponse


@pytest.fixture
def workspace(app, client, monkeypatch):
    owner, advisor, car, ownership, consultation = _create_context(suffix="83")
    consultation.status = "scheduled"
    db.session.commit()
    _configure(monkeypatch)
    path = f"/admin/consultations/{consultation.id}/assessment-billing"
    state = dict(calls=[], linked=False, invoice=None, payments=[], lose_reply=False)
    def gateway(url, *, data, headers, allow_redirects, **kwargs):
        assert not allow_redirects and headers["X-Aura-Signature"]
        payload = json.loads(data)
        state["calls"].append(payload)
        assert payload["owner_user_id"] == owner.id and payload["car_id"] == car.id
        assert payload["vin"] == car.vin and payload["advisor_user_id"] == advisor.id
        invoice = state["invoice"]
        if payload["action"] == "advisor_documents":
            return FakeResponse(dict(state="linked" if state["linked"] else "not_published",
                                     documents=[invoice] if invoice else [], payments=state["payments"]))
        assert payload["consultation_id"] == consultation.id and payload["ownership_id"] == ownership.id
        if payload["action"] == "open_assessment":
            assert payload["phone"] == owner.phone_number and "amount" not in payload
            state["linked"] = True
            return FakeResponse(dict(state="ready", consultation_id=consultation.id,
                                     invoice_id=invoice and invoice["id"]))
        assert payload["action"] == "record_assessment"
        assert payload["invoice_id"] == (invoice and invoice["id"])
        assert payload["method"] == "Bank transfer"
        if not invoice:
            invoice = state["invoice"] = dict(id=str(uuid4()), kind="invoice", number="INV-TEST",
                amount=payload["amount"], currency="₦", native_created=True, job_linked=True, published=False)
        payment = dict(id=str(uuid4()), invoice_id=invoice["id"], amount=payload["amount"],
                       has_receipt=False, paid_at=payload["paid_on"])
        state["payments"].append(payment)
        invoice["status"] = "paid"
        if state["lose_reply"]:
            raise requests.Timeout()
        return FakeResponse(dict(state="recorded", consultation_id=consultation.id,
                                 invoice_id=invoice["id"], payment_id=payment["id"]))
    monkeypatch.setattr(requests, 'post', gateway)
    _login(client, advisor.email)
    return path, state, consultation


def _open(client, path):
    response = client.post(path + "/workspace", data=dict(action="open", csrf_token=_csrf(client)),
                           follow_redirects=True)
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _form(client, html):
    return dict(action="record", csrf_token=_csrf(client), amount="25000.50",
                paid_on="2026-01-01", method="Bank transfer", transaction="BANK-TEST",
                confirmed="yes", intent=re.search(r'name="intent" value="([^"]+)"', html)[1])


def test_consultation_opens_and_records_once(workspace, client):
    path, state, consultation = workspace
    assert (path + "/workspace") in client.get(path).get_data(as_text=True)
    assert all(call["action"] == "advisor_documents" for call in state["calls"])
    html = _open(client, path)
    assert consultation.car.vin in html and consultation.client.name in html
    assert "Record assessment payment" in html and not state["payments"]
    data = _form(client, html)
    data.update(car_id="999", owner_user_id="999", invoice_id=str(uuid4()))
    result = client.post(path + "/workspace", data=data, follow_redirects=True)
    assert b"Payment confirmed" in result.data
    ref = db.session.get(ConsultationBillingReference, consultation.id)
    assert ref.invoice_id == state["invoice"]["id"]
    client.post(path + "/workspace", data=data)
    assert "Assessment fee paid" in _open(client, path)
    assert len(state["payments"]) == 1


def test_recovers_timeout_without_recording_again(workspace, client):
    path, state, consultation = workspace
    state["lose_reply"] = True
    data = _form(client, _open(client, path))
    result = client.post(path + "/workspace", data=data, follow_redirects=True)
    assert b"could not verify" in result.data
    assert not db.session.get(ConsultationBillingReference, consultation.id)
    assert "Assessment fee paid" in _open(client, path)
    assert db.session.get(ConsultationBillingReference, consultation.id).invoice_id == state["invoice"]["id"]
    assert len(state["payments"]) == 1


def test_existing_invoice_and_stale_balance(workspace, client):
    path, state, consultation = workspace
    state["invoice"] = dict(id=str(uuid4()), kind="invoice", number="INV-TEST", amount="30000.50",
                            status="partially_paid", currency="₦", native_created=True,
                            job_linked=True, published=False)
    state["payments"].append(dict(id=str(uuid4()), invoice_id=state["invoice"]["id"],
                                  amount="5000", has_receipt=False))
    html = _open(client, path)
    assert "25,000.50" in html
    data = _form(client, html)
    for invalid in (dict(amount="25001"), dict(amount="NaN"), dict(amount="0"), dict(amount="-1"),
                    dict(amount="0.001"), dict(confirmed=""), dict(intent="bad"), dict(paid_on="2999-01-01")):
        client.post(path + "/workspace", data={**data, **invalid})
    state["payments"][0]["amount"] = "4000"
    client.post(path + "/workspace", data=data)
    assert len(state["payments"]) == 1
    state["payments"][0]["amount"] = "5000"
    client.post(path + "/workspace", data=data)
    assert len(state["payments"]) == 2


def test_no_bridge_for_owner_or_expired_ownership(workspace, client, app):
    path, state, consultation = workspace
    other = app.test_client()
    _login(other, consultation.client.email)
    assert other.post(path + "/workspace", data=dict(action="open", csrf_token=_csrf(other))).status_code in (302,403)
    db.session.get(CarOwnership, consultation.ownership_id).is_active = False
    db.session.commit()
    client.post(path + "/workspace", data=dict(action="open", csrf_token=_csrf(client)))
    assert not state["calls"]


def test_no_open_without_csrf_or_when_disabled(workspace, client, monkeypatch):
    path, state, _ = workspace
    assert client.post(path + "/workspace", data=dict(action="open")).status_code in (400,403)
    monkeypatch.setenv("AURA_BILLING_CLIENT_VIEW_ENABLED", "false")
    client.post(path + "/workspace", data=dict(action="open", csrf_token=_csrf(client)))
    assert not state["calls"]
