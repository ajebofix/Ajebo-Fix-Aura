"""Synthetic bridge tests: no production data or financial documents written."""
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit
from html import unescape
import re

from extensions import db
from models import VehicleAssessment, CarOwnership
from models_professional_assessment import AssessmentFinding, AssessmentEntry, BillingIdentitySync, ConsultationBillingReference
from services import native_billing_handoff as handoff
from services.billing_client_bridge import BillingBridgeUnavailable
from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf


def _billing_destination(result):
    assert result.status_code == 200
    assert "form-action 'self'" in result.headers['Content-Security-Policy']
    assert b'native-billing-navigation.js' in result.data
    match = re.search(r'id="native-billing-destination" href="([^"]+)"', result.get_data(as_text=True))
    assert match
    return unescape(match.group(1))


def test_native_fee_reopens_exact_billing_document(app, client, monkeypatch):
    monkeypatch.setenv("AURA_NATIVE_BILLING_HANDOFF_ENABLED", "true")
    email, aid = _assessment_fixture(suffix=65)
    a = db.session.get(VehicleAssessment, aid)
    cid = a.consultation_id
    _login(client, email)
    document_id = str(uuid4())
    client_id, vid = str(uuid4()), str(uuid4())
    def gateway(payload):
        assert payload['action'] == 'open_native_billing'
        assert payload['car_id'] == a.car_id and payload['owner_user_id'] == a.consultation.client_id
        assert payload['purpose'] == 'assessment_fee'
        assert 'amount' not in payload and 'transaction' not in payload
        return dict(state='ready', owner_user_id=payload['owner_user_id'], car_id=payload['car_id'],
                    consultation_id=cid, client_id=client_id, vehicle_id=vid, document_id=document_id)
    monkeypatch.setattr(handoff, 'signed_advisor_request', gateway)
    path = f'/admin/consultations/{cid}/native-billing'
    for _ in range(2):
        result = client.post(path, data={'purpose':'assessment_fee','csrf_token':_csrf(client)})
        url=urlsplit(_billing_destination(result))
        assert url.hostname=='ajebo-fix-billing.vercel.app'
        assert parse_qs(url.query)=={'aura_open':['document'],'id':[document_id]}
    assert db.session.get(ConsultationBillingReference,cid).invoice_id==document_id
    assert ConsultationBillingReference.query.filter_by(consultation_id=cid).count()==1
    assert client.get(path).status_code==405


def test_durable_sync_and_retries(app, monkeypatch):
    monkeypatch.setenv("AURA_NATIVE_BILLING_HANDOFF_ENABLED", "true")
    _, aid = _assessment_fixture(suffix=66)
    a = db.session.get(VehicleAssessment, aid)
    owner, advisor = a.consultation.client, a.advisor_id
    key=handoff.enqueue_identity(owner,db.session.get(CarOwnership,a.consultation.ownership_id))
    db.session.commit()
    monkeypatch.setattr(handoff,'signed_advisor_request',lambda payload: {'state':'mapping_conflict'})
    assert not handoff.attempt_pending(advisor,key=key)
    row=db.session.get(BillingIdentitySync,key)
    assert row.state=='pending' and row.attempts==1
    handoff.enqueue_identity(owner,db.session.get(CarOwnership,a.consultation.ownership_id))
    db.session.commit()
    def gateway(payload):
        assert payload['action']=='sync_vehicle'
        return dict(state='ready',owner_user_id=payload['owner_user_id'],car_id=payload['car_id'],
                    client_id=str(uuid4()),vehicle_id=str(uuid4()))
    monkeypatch.setattr(handoff,'signed_advisor_request',gateway)
    assert handoff.attempt_pending(advisor,key=key)
    assert row.state=='synced'


def test_alternative_scopes_and_private_finding_exclusion(app):
    _, aid = _assessment_fixture(suffix=67)
    a = db.session.get(VehicleAssessment,aid)
    a.is_finalized=True
    for i,visibility in enumerate(('client','client','advisor')):
        f=AssessmentFinding(assessment_id=aid,system='bodywork_status',classification='verified',
            evidence_kind='observation',statement='Recorded panel',recommendation=f'Recommendation {i}',
            disclosure_confirmed=visibility=='client',visibility=visibility,provider='ajebo_fix',
            priority='optional',created_by=a.advisor_id)
        db.session.add(f)
        db.session.flush()
        db.session.add(AssessmentEntry(assessment_id=aid,kind='protocol',key='handoff-'+str(i)*16,
            author_id=a.advisor_id,payload={'Finding':str(f.id),'Description':'internal-only',
            'Treatment option':('A','B','C')[i],'Quantity':'2','Category':'Labour'}))
    db.session.commit()
    scope, options=handoff.repair_scope(a)
    assert 'Recommendation 2' not in scope and 'internal-only' not in scope
    assert [o['key'] for o in options]==['A','B']
    assert all(o['items'][0]['qty']==2 and o['items'][0]['unit_price']==0 for o in options)


def test_mismatch_fails_closed(app, monkeypatch):
    _,aid=_assessment_fixture(suffix=68)
    a=db.session.get(VehicleAssessment,aid)
    monkeypatch.setattr(handoff,'signed_advisor_request',lambda payload: {
        'state':'ready','owner_user_id':999999,'client_id':str(uuid4())})
    import pytest
    with pytest.raises(BillingBridgeUnavailable):
        handoff.sync_identity(a.consultation.client,a.advisor_id)


def test_reviewed_checkpoint_context_opens_draft_without_inventing_repairs(app, client, monkeypatch):
    monkeypatch.setenv('AURA_NATIVE_BILLING_HANDOFF_ENABLED', 'true')
    email, aid = _assessment_fixture(suffix=69)
    a = db.session.get(VehicleAssessment, aid)
    cid, car_id = a.consultation_id, a.car_id
    for key, payload in (
        ('pt-0-0', {'State':'critical','Observation':'PRIVATE INTERNAL OIL NOTE','Release':'yes','Client summary':'Oil level requires review'}),
        ('pt-2-1', {'State':'investigation_required','Observation':'PRIVATE INTERNAL STEERING NOTE','Release':'no','Client summary':'UNREVIEWED WORDING'}),
    ):
        db.session.add(AssessmentEntry(assessment_id=aid,kind='protocol',key=key,author_id=a.advisor_id,payload=payload))
    db.session.commit()
    scope, options = handoff.repair_scope(a)
    assert 'Engine & lubrication · Oil level: Oil level requires review' in scope
    assert 'PRIVATE INTERNAL' not in scope and 'UNREVIEWED WORDING' not in scope
    assert options == [{'key':'A','title':'Proposed repair scope','items':[]}]
    _login(client, email)
    edit = client.get(f'/admin/assessments/{aid}/edit')
    assert edit.status_code == 200 and b'2 saved checkpoint observations' in edit.data
    assert b'1 awaiting investigation' in edit.data
    vehicle = client.get(f'/admin/cars/{car_id}')
    assert vehicle.status_code == 200 and b'Continue saved assessment' in vehicle.data
    queue = client.get('/admin/consultations')
    assert queue.status_code == 200 and b'Continue saved assessment' in queue.data
    def gateway(payload):
        assert payload['purpose'] == 'repair_estimate'
        assert payload['options'] == options and payload['scope'] == scope
        return dict(state='ready', owner_user_id=payload['owner_user_id'], car_id=car_id,
                    consultation_id=cid, client_id=str(uuid4()), vehicle_id=str(uuid4()), job_id=str(uuid4()))
    monkeypatch.setattr(handoff,'signed_advisor_request',gateway)
    result = client.post(f'/admin/consultations/{cid}/native-billing', data={'purpose':'repair_estimate','csrf_token':_csrf(client)})
    assert parse_qs(urlsplit(_billing_destination(result)).query)['aura_open'] == ['job']
    assert db.session.get(VehicleAssessment,aid).status == 'draft'
