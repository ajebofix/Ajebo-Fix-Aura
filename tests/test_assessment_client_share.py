"""Private live owner links, preliminary exports, and addenda across finalization."""
from io import BytesIO
from test_assessment_draft_persistence import PASSWORD
from pypdf import PdfReader

from extensions import db
from models import CarOwnership, VehicleAssessment, TreatmentPlan
from services.assessment_lifecycle import AssessmentLifecycleService
from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf, _user


def test_private_client_link_and_preliminary_report_lifecycle(app):
    with app.app_context():
        advisor_email, aid = _assessment_fixture(suffix=814)
        assessment = db.session.get(VehicleAssessment, aid)
        assessment.engine_status = None
        owner_email = assessment.consultation.client.email
        car_id = assessment.car_id
        stranger_email = _user(suffix=998).email
        db.session.commit()
    # The fixture holds an application context; emulate separate real requests
    # so Flask-Login's cached g user is isolated between test clients.
    class IsolatedClient:
        def __init__(self, email=None):
            self.client = app.test_client()
            if email:
                with app.app_context():
                    _login(self.client, email)
        def __getattr__(self, key):
            def call(*args, **kwargs):
                with app.app_context():
                    return getattr(self.client, key)(*args, **kwargs)
            return call
    admin = IsolatedClient(advisor_email)
    owner = IsolatedClient(owner_email)
    stranger = IsolatedClient(stranger_email)
    base = f'/admin/assessments/{aid}'
    link = f'/assessments/{aid}/client-view'
    index = f'/cars/{car_id}/assessment-reports'
    assert b'Reports' in owner.get(f'/cars/{car_id}').data
    assert owner.get(link).status_code == 404
    response = owner.get(index)
    assert response.status_code == 200 and b'No reports available yet' in response.data
    assert link.encode() not in response.data
    assert 'no-store' in response.headers['Cache-Control']
    assert stranger.get(index).status_code == 404
    assert stranger.get(base+'/share').status_code == 403
    # Explicit sharing and CSRF; a GET alone never issues access.
    assert admin.get(base+'/share').status_code == 200
    assert owner.get(link).status_code == 404
    assert admin.post(base+'/share',data={'action':'enable'}).status_code == 400
    response = admin.post(base+'/share',data={'action':'enable','csrf_token':_csrf(admin.client)},
                          follow_redirects=True)
    assert response.status_code == 200 and b'Client link ready' in response.data
    assert link.encode() in response.data
    response = owner.get(index)
    assert b'Open preliminary assessment' in response.data and link.encode() in response.data
    anonymous = IsolatedClient()
    response = anonymous.get(link)
    assert response.status_code == 302
    assert 'next=' in response.location
    login_url = response.location
    login_page = anonymous.get(login_url)
    assert 'next=' in login_page.get_data(as_text=True)
    logged_in = anonymous.post(login_url,data={'csrf_token':_csrf(anonymous.client),
                              'email':owner_email,'password':PASSWORD},follow_redirects=False)
    assert logged_in.location == link
    assert anonymous.get(link).status_code == 200
    assert stranger.get(link).status_code == 404
    assert admin.get(link).status_code == 404
    assert owner.get(base+'/preliminary.pdf').status_code == 403
    response = owner.get(link)
    assert response.status_code == 200
    assert b'Preliminary assessment' in response.data
    assert b'Not assessed' in response.data
    assert b'View vehicle estimates' in response.data
    assert 'no-store' in response.headers['Cache-Control']
    # Private and explicitly approved findings remain distinct.
    for statement, disclosure in [('Private diagnostic marker','no'),('Reviewed steering marker','yes')]:
        assert admin.post(base+'/findings',data=dict(csrf_token=_csrf(admin.client),system='suspension_status',
            classification='verified',evidence_kind='observation',statement=statement,
            disclosure_confirmed=disclosure)).status_code == 302
    for visibility, statement in [('client','Additional investigation marker'),('internal','Internal addendum marker')]:
        result = admin.post(base+'/addenda',data=dict(csrf_token=_csrf(admin.client),category='additional_information',
            reason='Further inspection',visibility=visibility,client_text=statement if visibility=='client' else '',
            internal_text=statement if visibility=='internal' else '',idempotency_key='share-test-'+visibility))
        assert result.status_code == 302
    response = owner.get(link)
    assert b'Reviewed steering marker' in response.data
    assert b'Additional investigation marker' in response.data
    assert b'Private diagnostic marker' not in response.data
    assert b'Internal addendum marker' not in response.data
    response = admin.get(base+'/preliminary.pdf')
    assert response.status_code == 200
    preliminary = response.data
    text = ' '.join(p.extract_text() for p in PdfReader(BytesIO(preliminary)).pages)
    assert 'PRELIMINARY - NOT FINALIZED' in text
    assert 'Additional investigation marker' in text
    assert 'Private diagnostic marker' not in text and 'Internal addendum marker' not in text
    with app.app_context():
        a = db.session.get(VehicleAssessment, aid)
        assert a.status == 'draft' and not a.is_finalized and a.finalized_at is None
        assert TreatmentPlan.query.filter_by(assessment_id=aid).count() == 0
        a.engine_status = 'attention'
        AssessmentLifecycleService.finalize(assessment_id=aid,actor_user_id=a.advisor_id)
        db.session.commit()
    response = owner.get(link)
    assert response.status_code == 200 and b'Finalized assessment' in response.data
    assert b'Additional investigation marker' in response.data
    assert b'Preliminary assessment' not in response.data
    response = owner.get(index)
    assert b'Open final report' in response.data and link.encode() not in response.data
    pdf = owner.get(f'/assessments/{aid}/report.pdf')
    assert pdf.status_code == 200
    text = ' '.join(p.extract_text() for p in PdfReader(BytesIO(pdf.data)).pages)
    assert 'PRELIMINARY - NOT FINALIZED' not in text and 'Additional investigation marker' in text
    assert 'Internal addendum marker' not in text
    assert admin.post(base+'/share',data={'action':'revoke','csrf_token':_csrf(admin.client)}).status_code == 303
    assert owner.get(link).status_code == 404
    # An otherwise valid share cannot expose the vehicle after the scoped ownership ends.
    assert admin.post(base+'/share',data={'action':'enable','csrf_token':_csrf(admin.client)}).status_code == 303
    with app.app_context():
        a = db.session.get(VehicleAssessment, aid)
        db.session.get(CarOwnership, a.consultation.ownership_id).is_active = False
        db.session.commit()
    assert owner.get(link).status_code == 404
    assert owner.get(index).status_code == 404
