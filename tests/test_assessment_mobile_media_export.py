"""Synthetic iPhone-style evidence and client-safe export regression tests."""
from io import BytesIO

import av
from PIL import Image
import pytest

from evidence.assessment_media import sanitize_field_image, sanitize_field_video
from evidence.image_sanitizer import EvidenceImageValidationError
from evidence.models import VehicleEvidence
from evidence.storage import StoredEvidenceObject, RetrievedEvidenceObject
from extensions import db
from models import VehicleAssessment
from models_professional_assessment import AssessmentFinding, AssessmentEntry
from services.assessment_lifecycle import AssessmentLifecycleService
from test_assessment_draft_persistence import _assessment_fixture, _login, _csrf


def picture(format='HEIF'):
    buf = BytesIO()
    Image.new('RGB', (200, 120), 'blue').save(buf, format)
    return buf.getvalue()


def movie():
    target = BytesIO()
    with av.open(target, 'w', format='mov') as output:
        stream = output.add_stream('libx264', rate=10)
        stream.width, stream.height, stream.pix_fmt = 200, 120, 'yuv420p'
        output.metadata['title'] = 'PRIVATE_CONTAINER_MARKER'
        for i in range(10):
            for packet in stream.encode(av.VideoFrame.from_image(Image.new('RGB',(200,120),(i*20,50,100)))):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    return target.getvalue()


def test_mobile_photo_labels_and_safe_clip():
    for mime in ('image/heic','image/heif','image/x-heic','application/octet-stream',''):
        sanitized = sanitize_field_image(BytesIO(picture()), declared_content_type=mime)
        assert sanitized.content_type == 'image/jpeg'
        with Image.open(BytesIO(sanitized.payload)) as image:
            assert image.size == (200,120)
            assert not image.getexif()
    # iOS camera-library JPEG exports can retain the original HEIC MIME label.
    assert sanitize_field_image(BytesIO(picture('JPEG')),declared_content_type='image/heic').content_type=='image/jpeg'
    with pytest.raises(EvidenceImageValidationError):
        sanitize_field_image(BytesIO(picture('PNG')),declared_content_type='image/jpeg')
    with pytest.raises(EvidenceImageValidationError):
        sanitize_field_video(BytesIO(picture('JPEG')),declared_content_type='video/quicktime')
    video=sanitize_field_video(BytesIO(movie()),declared_content_type='video/quicktime')
    assert video.content_type=='video/mp4'
    assert b'PRIVATE_CONTAINER_MARKER' not in video.payload
    with av.open(BytesIO(video.payload)) as reader:
        assert len(list(reader.decode(video=0)))==10


def test_existing_finding_photo_video_review_and_export(app,monkeypatch):
    class Store:
        provider_name = 'r2'

        def __init__(self):
            self.data = {}

        def put_bytes(self,object_key,payload,content_type):
            self.data[object_key] = payload
            return StoredEvidenceObject('r2',object_key,len(payload))

        def get_bytes(self,object_key,max_bytes):
            payload=self.data[object_key]
            return RetrievedEvidenceObject('r2',object_key,payload,len(payload))

    for key,value in dict(EVIDENCE_IMAGE_INTAKE_ENABLED=True,EVIDENCE_RETRIEVAL_ENABLED=True,
                          EVIDENCE_RETENTION_DAYS='30',EVIDENCE_RETRIEVAL_GRANT_SECONDS='60').items():
        monkeypatch.setitem(app.config,key,value)
    monkeypatch.setitem(app.extensions,'evidence_storage_provider',Store())
    with app.app_context():
        email,aid=_assessment_fixture(suffix=292)
    client=app.test_client()
    _login(client,email)
    token=_csrf(client)
    base=f'/admin/assessments/{aid}'
    assert client.post(base+'/findings',data=dict(csrf_token=token,system='suspension_status',
        classification='verified',evidence_kind='observation',statement='Heavy steering observed')).status_code==302
    with app.app_context():
        finding=AssessmentFinding.query.filter_by(assessment_id=aid).one()
        fid=finding.id
    ids=[]
    for raw,name,mime in ((picture(),'IMG_1234.HEIC','application/octet-stream'),(movie(),'IMG_1235.MOV','video/quicktime')):
        result=client.post(base+'/capture',data=dict(image=(BytesIO(raw),name,mime),source='library',
            consent_confirmed='true',csrf_token=token))
        assert result.status_code==201,result.data
        ids.append(str(result.json['id']))
    with app.app_context():
        for eid in ids:
            media=db.session.get(VehicleEvidence,int(eid))
            assert media.visibility=='advisor' and media.review_status=='pending_review'
        assert db.session.get(VehicleEvidence,int(ids[-1])).evidence_type=='video'
    response=client.get(base+'/export-preview')
    assert response.status_code==200 and b'Draft preview' in response.data
    assert b'Heavy steering observed' not in response.data
    fields=dict(csrf_token=token,target_finding_id=str(fid),evidence_id=ids,disclosure_confirmed='yes',
                statement='THIS MUST NOT OVERWRITE SAVED WORDING')
    assert client.post(base+'/findings',data=fields).status_code==400
    fields.update({'release_'+eid:'yes' for eid in ids})
    result=client.post(base+'/findings',data=fields)
    assert result.status_code==302,result.data
    with app.app_context():
        assert AssessmentFinding.query.filter_by(assessment_id=aid).count()==1
        finding=db.session.get(AssessmentFinding,fid)
        assert finding.statement=='Heavy steering observed' and finding.disclosure_confirmed
        assert AssessmentEntry.query.filter_by(assessment_id=aid,finding_id=fid,kind='attachment').count()==2
        for eid in ids:
            media=db.session.get(VehicleEvidence,int(eid))
            assert media.visibility=='client' and media.review_status=='accepted'
    assert b'Heavy steering observed' in client.get(base+'/export-preview').data
    with app.app_context():
        a=db.session.get(VehicleAssessment,aid)
        AssessmentLifecycleService.finalize(assessment_id=aid,actor_user_id=a.advisor_id)
        db.session.commit()
    pdf=client.get(f'/assessments/{aid}/report.pdf?photos=approved')
    assert pdf.status_code==200,pdf.data[:500]
    from pypdf import PdfReader
    pages=PdfReader(BytesIO(pdf.data)).pages
    assert any(len(page.images)>0 for page in pages)
    assert client.post(base+'/capture',data=dict(csrf_token=token)).status_code==409
