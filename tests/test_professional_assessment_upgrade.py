from services.assessment_systems import SYSTEMS
from services.assessment_risk_engine import calculate_assessment_risk
from services.assessment_lifecycle import AssessmentLifecycleService
from services.assessment_report_builder import build_assessment_report
from models_professional_assessment import AssessmentFinding, AssessmentReportSnapshot, AssessmentReportVersion
from models import VehicleAssessment
from extensions import db
from test_assessment_lifecycle import _create_context


def test_unassessed_systems_never_imply_low_risk():
    assessment = VehicleAssessment()
    assessment.risks = []
    risk = calculate_assessment_risk(assessment)
    assert risk["assessed"] == 0 and risk["score"] is None
    assert risk["level"] == "incomplete"
    assessment.braking_status = "critical"
    assert calculate_assessment_risk(assessment)["level"] == "critical"
    for field in SYSTEMS:
        setattr(assessment, field, "healthy")
    assert calculate_assessment_risk(assessment)["level"] == "healthy"


def test_frozen_report_does_not_include_private_findings_or_mutable_vehicle_data(app):
    with app.app_context():
        owner, advisor, car, ownership, consultation = _create_context(suffix="93")
        assessment = AssessmentLifecycleService.start_or_resume(consultation_id=consultation.id, actor_user_id=advisor.id)
        AssessmentLifecycleService.save_draft(assessment_id=assessment.id, actor_user_id=advisor.id, scalar_updates={field:"not_assessed" for field in SYSTEMS})
        for visibility, statement in (("advisor", "PRIVATE_MARKER"), ("client", "Authorized steering observation")):
            db.session.add(AssessmentFinding(assessment_id=assessment.id, system="suspension_status", classification="verified", evidence_kind="observation", statement=statement, provider="ajebo_fix", priority="investigation", visibility=visibility, disclosure_confirmed=visibility=="client", created_by=advisor.id))
        AssessmentLifecycleService.finalize(assessment_id=assessment.id, actor_user_id=advisor.id)
        db.session.commit()
        assert db.session.get(AssessmentReportSnapshot, assessment.id)
        first = build_assessment_report(assessment=assessment)
        original = db.session.get(AssessmentReportVersion, (assessment.id, first["version"]))
        assert original.pdf.startswith(b"%PDF-")
        original_bytes = original.pdf
        car.current_mileage += 1000
        car.model = "CHANGED MODEL"
        db.session.commit()
        second = build_assessment_report(assessment=assessment)
        assert first == second
        assert "PRIVATE_MARKER" not in str(second)
        assert "Authorized steering observation" in str(second)
        assert second["risk"]["score"] is None
        AssessmentLifecycleService.add_correction(assessment_id=assessment.id, actor_user_id=advisor.id, category="clarification", reason="Synthetic clarification", visibility="client", client_text="Additional test note", idempotency_key="synthetic-archive-1")
        db.session.commit()
        amended = build_assessment_report(assessment=assessment)
        assert amended["version"] != first["version"]
        assert db.session.get(AssessmentReportVersion, (assessment.id, first["version"])).pdf == original_bytes
        assert db.session.get(AssessmentReportVersion, (assessment.id, amended["version"])).pdf.startswith(b"%PDF-")


def test_draft_autosave_and_finding_access(app):
    from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf
    with app.app_context():
        email, assessment_id = _assessment_fixture(suffix=94)
    browser = app.test_client()
    _login(browser, email)
    headers = {"X-CSRF-Token": _csrf(browser)}
    path = f"/admin/assessments/{assessment_id}/system-draft"
    response = browser.post(path, json={"field": "braking_status", "value": "critical", "previous": "not_assessed"}, headers=headers)
    assert response.status_code == 200
    assert response.json["risk"]["level"] == "critical"
    assert browser.post(path, json={"field": "braking_status", "value": "healthy", "previous": "not_assessed"}, headers=headers).status_code == 409
    findings = f"/admin/assessments/{assessment_id}/findings"
    assert browser.get(findings).status_code == 200
    fields = {"csrf_token": _csrf(browser), "system": "bodywork_status", "body_area": "Bonnet", "classification": "confirmed", "evidence_kind": "dtc", "statement": "Synthetic code"}
    assert browser.post(findings, data=fields).status_code == 400
    fields.update(classification="verified", evidence_kind="observation", statement="Synthetic paint finding")
    assert browser.post(findings, data=fields).status_code == 302
    with app.app_context():
        finding = AssessmentFinding.query.filter_by(assessment_id=assessment_id).one()
        assert finding.visibility == "advisor"
        owner_email = db.session.get(VehicleAssessment, assessment_id).consultation.client.email
    outsider = app.test_client()
    _login(outsider, owner_email)
    owner_token = _csrf(outsider)
    assert outsider.post(path, json={"field":"braking_status","value":"healthy","previous":"critical"}, headers={"X-CSRF-Token":owner_token}).status_code in {302, 403}
    assert outsider.get(findings).status_code in {302, 403}
    with app.app_context():
        assert db.session.get(VehicleAssessment, assessment_id).braking_status == "critical"


def test_assessment_payment_requires_native_payment_record():
    from types import SimpleNamespace
    from services.assessment_billing import derive_assessment_payment
    ref = SimpleNamespace(invoice_id="invoice-1")
    invoice = {"id":"invoice-1","kind":"invoice","status":"paid","amount":"50000"}
    inventory = {"state":"linked","documents":[invoice],"payments":[]}
    assert derive_assessment_payment(ref, inventory)["state"] == "pending"
    inventory["payments"] = [{"invoice_id":"invoice-1","amount":"50000","has_receipt":True,"receipt_document_id":"receipt-1"}]
    assert derive_assessment_payment(ref, inventory)["state"] == "confirmed"
    assert derive_assessment_payment(ref, {"state":"unavailable"})["state"] == "unverified"


def test_field_photos_and_resume(app, monkeypatch):
    from io import BytesIO
    from PIL import Image
    from evidence.storage import StoredEvidenceObject
    from models_professional_assessment import AssessmentEntry
    from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf

    class Store:
        provider_name = "r2"
        writes = 0

        def put_bytes(self, object_key, payload, content_type):
            self.writes += 1
            with Image.open(BytesIO(payload)) as image:
                assert not image.getexif()
            return StoredEvidenceObject("r2", object_key, len(payload))

    storage = Store()
    monkeypatch.setitem(app.config, "EVIDENCE_IMAGE_INTAKE_ENABLED", True)
    monkeypatch.setitem(app.config, "EVIDENCE_RETENTION_DAYS", "30")
    monkeypatch.setitem(app.extensions, "evidence_storage_provider", storage)
    with app.app_context():
        email, aid = _assessment_fixture(suffix=97)
        a = db.session.get(VehicleAssessment, aid)
        a.car.brand, a.car.model = 'Lexus', 'GS'
        owner = a.consultation.client.email
        db.session.commit()
    c = app.test_client()
    _login(c, email)
    path = f"/admin/assessments/{aid}"
    token = _csrf(c)

    def upload(raw, fmt, consent="true"):
        return c.post(path + "/capture", data=dict(image=(BytesIO(raw), "test." + fmt, "image/" + fmt),
            csrf_token=token, consent_confirmed=consent, source="library"))

    ids = []
    for i, fmt in enumerate(("jpeg", "png", "webp", "heif")):
        buf = BytesIO()
        Image.new("RGB", (160, 120), (30*i, 80, 10)).save(buf, format=fmt.upper())
        raw = buf.getvalue()
        if not i:
            raw += bytes(2200000)
        result = upload(raw, fmt)
        assert result.status_code == 201, result.data[:200]
        ids.append(str(result.json["id"]))
        assert str(upload(raw, fmt).json["id"]) == ids[-1]
    assert storage.writes == 4
    assert upload(raw, fmt, "false").status_code == 403
    assert upload(b"junk", "jpeg").status_code == 400
    assert upload(bytes(16777217), "jpeg").status_code == 400
    headers = {"X-CSRF-Token": token}
    draft = dict(statement="Heavy steering reported", media=",".join(ids))
    assert c.post(path+"/compose", json=dict(version=0, fields=draft), headers=headers).json["version"] == 1
    assert c.post(path+"/compose", json=dict(version=0, fields={}), headers=headers).status_code == 409
    assert b"Heavy steering reported" in c.get(path+"/findings").data
    data = dict(csrf_token=token, evidence_id=ids, classification="pending", system="suspension_status",
                statement="Heavy steering reported", evidence_kind="photo", revision="1")
    assert c.post(path+"/findings", data={**data, "disclosure_confirmed":"yes"}).status_code == 400
    assert c.post(path+"/findings", data=data).status_code == 302
    assert c.post(path+"/findings", data=data).status_code == 409
    with app.app_context():
        assert AssessmentEntry.query.filter_by(kind="attachment", assessment_id=aid).count() == 4
    other = app.test_client()
    with app.app_context():
        _login(other, owner)
        with other.session_transaction() as session:
            assert int(session["_user_id"]) == db.session.get(VehicleAssessment,aid).consultation.client_id
        assert other.post(path+"/capture", data={"csrf_token":_csrf(other)}).status_code == 403


def test_apvap_protocol_lexus(app):
    from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf
    from pypdf import PdfReader
    from io import BytesIO
    with app.app_context():
        email, aid = _assessment_fixture(suffix=98)
        a = db.session.get(VehicleAssessment, aid)
        a.car.brand, a.car.model = 'Lexus','GS'
        advisor = a.advisor_id
        db.session.commit()
    c = app.test_client()
    _login(c,email)
    base = f'/admin/assessments/{aid}'
    headers = {'X-CSRF-Token':_csrf(c)}

    def post(key, fields, version=0):
        return c.post(base+'/protocol',json=dict(key=key,fields=fields,version=version),headers=headers)

    assert c.get(base+'/protocol').status_code == 200
    assert post('scope',{'Preliminary':'yes','Bodywork & restoration':'yes','Powertrain':'Hybrid'}).status_code==200
    assert post('pt-0-0',{'State':'not_applicable'}).status_code==422
    assert post('pt-13-0',{'State':'healthy'}).status_code==403
    assert post('pt-2-1',{'State':'critical','Observation':'PRIVATE_MARKER'}).json['counts']['critical']
    assert post('pt-2-1',{'State':'healthy'}).status_code==409
    assert post('road-0000000000000000',{'Performed':'Yes'}).status_code==422
    concern='concern-0000000000000001'
    assert post(concern,{'Reported symptom':'Heavy steering','Release':'yes','Client summary':'Steering concern reported'}).status_code==200
    assert post('concern-0000000000000002',{'Reported symptom':'Oil loss'}).status_code==200
    assert post('investigation-0000000000000001',{'Related':concern,'Hypotheses':'Unresolved'}).status_code==200
    assert post('measurement-0000000000000001',{'Type':'Synthetic test','Value':'11.9','Unit':'V'}).json['interpretation']=='Requires verification'
    for n,method in enumerate(['Polishing','Panel replacement']):
        assert post('panel-'+str(n)*16,{'Panel':'Bonnet','Method':method}).status_code==200
    assert c.get(base+'/protocol').status_code==200
    with app.app_context():
        AssessmentLifecycleService.save_draft(assessment_id=aid, actor_user_id=advisor,scalar_updates={s:'healthy' for s in SYSTEMS})
        AssessmentLifecycleService.finalize(assessment_id=aid,actor_user_id=advisor)
        db.session.commit()
        report=build_assessment_report(assessment=db.session.get(VehicleAssessment,aid))
        assert report['risk']['level']=='critical' and report['risk']['score'] is None
        assert report['protocol']['assessed']==1
        pdf=db.session.get(AssessmentReportVersion,(aid,report['version'])).pdf
        text=' '.join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)
        assert 'Steering concern reported' in text and 'PRIVATE_MARKER' not in text
    assert post('pt-2-1',{'State':'healthy'},1).status_code==409


def test_apvap_draft_estimate_link_is_idempotent(app, monkeypatch):
    from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf
    from models_professional_assessment import AssessmentEstimateReference
    from services import assessment_billing
    import uuid
    with app.app_context():
        email, aid = _assessment_fixture(suffix=99)
        a = db.session.get(VehicleAssessment, aid)
        cid = a.consultation_id
        f = AssessmentFinding(assessment_id=aid,system='bodywork_status',classification='verified',
            evidence_kind='observation',statement='Synthetic paint mark',recommendation='Review finish',
            provider='collaborator',priority='optional',visibility='client',disclosure_confirmed=True,created_by=a.advisor_id)
        db.session.add(f)
        db.session.commit()
        fid = f.id
    c=app.test_client()
    _login(c,email)
    token=_csrf(c)
    fields={'Finding':str(fid),'Category':'Labour','Treatment option':'A','Description':'Panel restoration','Quantity':'1'}
    assert c.post(f'/admin/assessments/{aid}/protocol',json={'key':'handoff-1111111111111111','fields':fields,'version':0},
                  headers={'X-CSRF-Token':token}).status_code==200
    with app.app_context():
        a=db.session.get(VehicleAssessment,aid)
        AssessmentLifecycleService.finalize(assessment_id=aid,actor_user_id=a.advisor_id)
        db.session.commit()
    doc={'kind':'estimate','status':'draft','native_created':True,'number':'SYNTHETIC','id':str(uuid.uuid4())}
    monkeypatch.setattr(assessment_billing,'advisor_billing_inventory',lambda **kwargs:dict(state='linked',documents=[doc],payments=[]))
    path=f'/admin/consultations/{cid}/assessment-billing'
    data=dict(csrf_token=token,confirmed='yes',action='link_estimate',document_id=doc['id'],finding_id=fid,option='A',category='labour')
    for _ in range(2):
        assert c.post(path,data=data).status_code==302
    assert b'Panel restoration' in c.get(path).data
    with app.app_context():
        assert AssessmentEstimateReference.query.filter_by(assessment_id=aid).count()==1


def test_illustrated_copy_respects_retention_and_preserves_archive(app,monkeypatch):
    from datetime import datetime,timedelta
    from io import BytesIO
    from pypdf import PdfReader
    from PIL import Image
    from evidence.storage import StoredEvidenceObject,RetrievedEvidenceObject
    from evidence.models import VehicleEvidence
    from test_assessment_draft_persistence import _assessment_fixture,_login,_csrf

    class Store:
        provider_name='r2'

        def put_bytes(self,object_key,payload,content_type):
            self.data=payload
            return StoredEvidenceObject('r2',object_key,len(payload))

        def get_bytes(self,object_key,max_bytes):
            return RetrievedEvidenceObject('r2',object_key,self.data,len(self.data))

    for key,value in dict(EVIDENCE_IMAGE_INTAKE_ENABLED=True,EVIDENCE_RETRIEVAL_ENABLED=True,
                          EVIDENCE_RETENTION_DAYS='30',EVIDENCE_RETRIEVAL_GRANT_SECONDS='60').items():
        monkeypatch.setitem(app.config,key,value)
    monkeypatch.setitem(app.extensions,'evidence_storage_provider',Store())
    with app.app_context():
        email,aid=_assessment_fixture(suffix=95)
    c=app.test_client()
    _login(c,email)
    token=_csrf(c)
    base=f'/admin/assessments/{aid}'
    buf=BytesIO()
    Image.new('RGB',(450,300),'blue').save(buf,'JPEG')
    buf.seek(0)
    eid=c.post(base+'/capture',data=dict(csrf_token=token,image=(buf,'test.jpg'),source='camera',consent_confirmed='true')).json['id']
    with app.app_context():
        a=db.session.get(VehicleAssessment,aid)
        owner=a.consultation.client.email
        e=db.session.get(VehicleEvidence,eid)
        e.visibility='client'
        e.review_status='accepted'
        e.reviewed_at=datetime.utcnow()
        e.reviewed_by_user_id=a.advisor_id
        db.session.commit()
    assert c.post(base+'/findings',data=dict(csrf_token=token,system='bodywork_status',classification='verified',
        evidence_kind='photo',statement='Example approved panel',evidence_id=str(eid),disclosure_confirmed='yes',illustrate='yes')).status_code==302
    with app.app_context():
        a=db.session.get(VehicleAssessment,aid)
        AssessmentLifecycleService.finalize(assessment_id=aid,actor_user_id=a.advisor_id)
        db.session.commit()
    pdf=f'/assessments/{aid}/report.pdf'
    other=app.test_client()
    # conftest keeps a Flask app context alive. Give the owner a separate
    # context so Flask-Login cannot reuse the advisor cached on g.
    with app.app_context():
        from test_assessment_download_authorization import _login as login_owner
        login_owner(other,owner)
        with other.session_transaction() as session:
            assert int(session["_user_id"]) == db.session.get(VehicleAssessment,aid).consultation.client_id
        archived=other.get(pdf).data
        assert archived.startswith(b'%PDF')
        copy=other.get(pdf+'?photos=approved')
        assert copy.status_code==200
        pages=PdfReader(BytesIO(copy.data)).pages
        assert any(len(page.images)>0 for page in pages)
        assert any('Example approved panel' in page.extract_text() for page in pages)
        with app.app_context():
            db.session.get(VehicleEvidence,eid).retention_until=datetime.utcnow()-timedelta(days=1)
            db.session.commit()
        assert other.get(pdf+'?photos=approved').status_code==410
        assert other.get(pdf).data==archived
