"""Conservative media boundary after a recorded transfer; no retroactive grants."""
from models import CarOwnership, VehicleEvent
from services.health_evidence import utc_naive


def current_stewardship_allows(evidence):
    """Preserve first-owner legacy behavior, but never inherit a prior owner's media."""
    rows = CarOwnership.query.filter_by(car_id=evidence.car_id).all()
    active = [row for row in rows if row.is_active]
    if len(active) != 1:
        return False
    if len(rows) == 1:
        return True
    ownership = active[0]
    if not evidence.uploaded_at or not ownership.start_date:
        return False
    if utc_naive(evidence.uploaded_at) < utc_naive(ownership.start_date):
        return False
    if evidence.review_status in {"accepted", "rejected"}:
        event = VehicleEvent.query.filter_by(car_id=evidence.car_id, ownership_id=ownership.id,
            subject_type="vehicle_evidence", subject_id=evidence.id, event_type="evidence.reviewed",
            visibility="client", is_deleted=False).order_by(VehicleEvent.id.desc()).first()
        return bool(event and event.new_state == evidence.review_status)
    return evidence.review_status == "pending_review"
