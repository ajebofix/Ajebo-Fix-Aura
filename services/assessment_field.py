"""APVAP authenticated work items. Caller locks the assessment for each mutation."""
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
from flask import abort, current_app, jsonify, request
from flask_login import current_user, login_required
from extensions import db
from models import VehicleAssessment, CarOwnership
from models_professional_assessment import AssessmentEntry as Entry
from security.access import resolve_vehicle_authority
from evidence.models import VehicleEvidence
from evidence.stewardship import current_stewardship_allows
from evidence.intake import create_image_evidence, EvidenceIntakeError, EvidenceIntakeAccessError
from evidence.image_sanitizer import EvidenceImageValidationError, _read_bounded
from evidence.assessment_media import LIMIT, VIDEO_LIMIT, is_field_video


def editable(aid):
    a = VehicleAssessment.query.filter_by(id=aid).with_for_update().populate_existing().first_or_404()
    if resolve_vehicle_authority(current_user.id, a.car_id) != 'advisor':
        abort(403)
    if a.is_finalized or a.status != 'draft' or a.consultation.status != 'in_progress':
        abort(409)
    if not CarOwnership.query.filter_by(id=a.consultation.ownership_id, car_id=a.car_id,
                                        user_id=a.consultation.client_id, is_active=True).first():
        abort(403)
    return a


def available(e, car_id):
    return (e and e.car_id == car_id and e.storage_state == 'available' and not e.deleted_at
            and e.review_status != 'rejected' and (not e.retention_until or e.retention_until > datetime.utcnow())
            and current_stewardship_allows(e))


@login_required
def capture(assessment_id):
    a = editable(assessment_id)
    config = current_app.config
    if not config.get('EVIDENCE_IMAGE_INTAKE_ENABLED'):
        return jsonify(message='Evidence storage unavailable. Keep your original.'), 503
    if not current_user.email_verified_at or request.form.get('consent_confirmed') != 'true':
        abort(403)
    file = request.files.get('image')
    source = request.form.get('source')
    if not file or source not in ('camera', 'library', 'files'):
        abort(400)
    try:
        video = is_field_video(file.filename, file.mimetype)
        raw = _read_bounded(file.stream, VIDEO_LIMIT if video else LIMIT)
        key = f'media:{current_user.id}:' + sha256(raw).hexdigest()
        row = Entry.query.filter_by(assessment_id=a.id, key=key).first()
        now = datetime.utcnow()
        if row and row.evidence_id:
            old = db.session.get(VehicleEvidence, row.evidence_id)
            if available(old, a.car_id):
                return jsonify(id=old.id, content_type=old.content_type, duplicate=True)
            if old and old.storage_state == 'pending' and row.updated_at > now - timedelta(minutes=10):
                return jsonify(message='Upload still processing. Retry shortly.'), 409
        if not row:
            row = Entry(assessment_id=a.id, key=key, kind='upload', author_id=current_user.id)
        row.payload = {'source': source, 'received': now.isoformat(), 'file_modified': request.form.get('modified', '')[:32]}
        result = create_image_evidence(user_id=current_user.id, car_id=a.car_id, file_stream=BytesIO(raw),
            declared_content_type=file.mimetype, purpose='assessment_evidence', consent_confirmed=True,
            requested_visibility='advisor', retention_days=config.get('EVIDENCE_RETENTION_DAYS'),
            storage_provider=current_app.extensions.get('evidence_storage_provider'),
            storage_config=config, assessment_upload=row, assessment_video=video)
        return jsonify(id=result.evidence_id, content_type=result.content_type), 201
    except EvidenceImageValidationError as exc:
        return jsonify(message=str(exc)), 400
    except EvidenceIntakeAccessError:
        abort(403)
    except EvidenceIntakeError:
        return jsonify(message='Storage did not confirm this upload. Retry.'), 503


def draft(aid):
    return Entry.query.filter_by(assessment_id=aid, key=f'composer:{current_user.id}').first()


@login_required
def compose(assessment_id):
    a = editable(assessment_id)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('fields'), dict):
        abort(400)
    fields = data['fields']
    if len(fields) > 100 or any(len(k) > 60 or not isinstance(v, str) or len(v) > 4000 for k, v in fields.items()):
        abort(400)
    row = draft(a.id)
    if (row.version if row else 0) != data.get('version'):
        if row and row.payload == fields:
            return jsonify(version=row.version)
        abort(409)
    if not row:
        row = Entry(assessment_id=a.id, key=f'composer:{current_user.id}', kind='composer', author_id=current_user.id, version=0)
        db.session.add(row)
    row.payload = fields
    row.version += 1
    db.session.commit()
    return jsonify(version=row.version)
