"""Generate an on-demand illustrated copy without extending media retention."""
from io import BytesIO
from flask import abort, current_app
from flask_login import current_user
from PIL import Image
from evidence.models import VehicleEvidence
from evidence.retrieval import (
    create_retrieval_grant, retrieve_private_content, EvidenceRetrievalError,
)
from extensions import db
from models_professional_assessment import AssessmentEntry
from services.assessment_field import available


def approved(media, car_id):
    return (available(media, car_id) and media.visibility=='client' and media.review_status=='accepted'
            and media.reviewed_by_user_id and media.reviewed_at and media.evidence_type=='image'
            and media.content_type in ('image/jpeg','image/png','image/webp')
            and media.byte_size <= 5242880 and media.retention_until and media.consent_basis)


def references(assessment, finding):
    entries=AssessmentEntry.query.filter_by(assessment_id=assessment.id,kind='attachment',finding_id=finding.id)
    images=[]
    for link in entries:
        if link.payload.get('illustrate')!='yes' or not link.evidence_id:
            continue
        media=db.session.get(VehicleEvidence,link.evidence_id)
        if approved(media,assessment.car_id):
            images.append({'id':media.id,'digest':media.sha256})
    return images


def illustrated_copy(assessment,report):
    config=current_app.config
    if not current_user.email_verified_at or not config.get('EVIDENCE_RETRIEVAL_ENABLED'):
        abort(403)
    count=sum(len(f.get('photos',[])) for f in report['findings'])
    if not 0 < count <= 16:
        abort(409,'Illustrated copy unavailable. Download the archived report.')
    for finding in report['findings']:
        for ref in finding.get('photos',[]):
            media=db.session.get(VehicleEvidence,ref['id'])
            if not approved(media,assessment.car_id) or media.sha256!=ref['digest']:
                abort(410,'Photograph no longer available. Use the archived report.')
            args=dict(user_id=current_user.id,evidence_id=media.id,secret_key=config['SECRET_KEY'],
                      grant_seconds=config.get('EVIDENCE_RETRIEVAL_GRANT_SECONDS'))
            try:
                grant=create_retrieval_grant(**args)
                content=retrieve_private_content(**args,token=grant.token,storage_config=config,
                    storage_provider=current_app.extensions.get('evidence_storage_provider'))
                with Image.open(BytesIO(content.payload),formats=('JPEG','PNG','WEBP')) as img:
                    img.thumbnail((1200,900))
                    out=BytesIO()
                    img.convert('RGB').save(out,format='JPEG',quality=90)
                    finding.setdefault('illustrations',[]).append((media.id,out.getvalue()))
            except (EvidenceRetrievalError, OSError, ValueError):
                abort(503,'Private photo unavailable. Download the archived report.')
    from services.assessment_report_pdf import build_assessment_pdf
    return build_assessment_pdf(report=dict(report,illustrated=True))
