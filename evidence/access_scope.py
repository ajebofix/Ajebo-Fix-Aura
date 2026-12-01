"""Conservative client evidence scope across ownership transfers.

Legacy evidence predates an explicit ownership foreign key. For a vehicle with
only one stewardship record, preserve existing access. After a transfer, require
current attribution and reject material already attributed to another stewardship.
"""
from models import CarOwnership, VehicleEvent


def active_evidence_ownership(car_id):
    rows = CarOwnership.query.filter_by(car_id=car_id, is_active=True).all()
    return rows[0] if len(rows) == 1 else None


def client_evidence_in_scope(evidence, ownership):
    if (ownership is None or not ownership.is_active or ownership.car_id != evidence.car_id
            or evidence.visibility != "client"):
        return False
    prior = CarOwnership.query.filter(
        CarOwnership.car_id == evidence.car_id, CarOwnership.id != ownership.id).first()
    if prior is None:
        return True
    if not evidence.uploaded_at or not ownership.start_date or evidence.uploaded_at < ownership.start_date:
        return False
    events = VehicleEvent.query.filter_by(car_id=evidence.car_id, subject_type="vehicle_evidence",
                                          subject_id=evidence.id).all()
    if any(e.ownership_id != ownership.id for e in events):
        return False
    return (evidence.uploaded_by_user_id == ownership.user_id
            or any(e.ownership_id == ownership.id and not e.is_deleted and e.visibility == "client"
                   and e.event_type == "evidence.reviewed" for e in events))


def reviewed_documents_visible(user):
    """Reuse the existing reviewed-evidence feature and verified-email boundary."""
    from flask import current_app, has_app_context

    return bool(has_app_context() and current_app.config.get("EVIDENCE_TIMELINE_ENABLED", False)
                and user and getattr(user, "email_verified_at", None))


def reviewed_evidence_anchor(evidence_id):
    """Opaque in-page navigation only; never an authorization grant or media URL."""
    import hashlib
    import hmac
    from flask import current_app, has_app_context

    if not has_app_context():
        return None
    secret = current_app.config.get("SECRET_KEY")
    if not secret:
        return None
    key = secret.encode() if isinstance(secret, str) else secret
    digest = hmac.new(key, f"f12-reviewed-evidence:{evidence_id}".encode(), hashlib.sha256).hexdigest()
    return "reviewed-evidence-" + digest[:24]
