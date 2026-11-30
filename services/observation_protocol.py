"""Concern-specific monitoring. Time, silence and repair completion never verify resolution."""
from datetime import datetime, timedelta

from evidence.models import EvidenceLink
from extensions import db
from health.observation_models import ObservationDecision
from models import Car, CarFault, CarOwnership, VehicleEvent
from security.access import resolve_vehicle_authority
from services.evidence_conflicts import _accepted_evidence, health_conflict_projection


class ObservationError(ValueError):
    pass


def _text(value, label):
    value = (value or "").strip()
    if not 12 <= len(value) <= 3000:
        raise ObservationError(f"Document {label} (12–3000 characters).")
    return value


def _int(value, label, minimum=0, maximum=10000000):
    try:
        value = int(value)
    except (ValueError, TypeError) as exc:
        raise ObservationError(f"Enter valid {label}.") from exc
    if not minimum <= value <= maximum:
        raise ObservationError(f"Enter valid {label}.")
    return value


def _date(value, label):
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise ObservationError(f"Enter {label}.") from exc
    if parsed.tzinfo is not None:
        from datetime import timezone
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _events(car, ownership):
    return VehicleEvent.query.filter_by(car_id=car.id, ownership_id=ownership.id,
                                        is_deleted=False).all()


def _scoped_concerns(car, ownership, events):
    ids = {e.subject_id for e in events if e.subject_type == "reported_concern"}
    return [c for c in CarFault.query.filter_by(car_id=car.id).all()
            if c.id in ids or (c.reported_by == ownership.user_id and c.reported_at
                               and c.reported_at >= ownership.start_date)]


def _history(car, ownership):
    return ObservationDecision.query.filter_by(car_id=car.id, ownership_id=ownership.id).order_by(
        ObservationDecision.concern_id, ObservationDecision.version).all()


def _recurrence(events, concern_id, plan):
    start = datetime.fromisoformat(plan["started_at"])
    return any(e.subject_type == "reported_concern" and e.subject_id == concern_id
               and e.event_type == "concern.reopened"
               and ((e.recorded_at and e.recorded_at >= start) or (e.occurred_at and e.occurred_at >= start))
               for e in events)


def _support(car, ownership, concern_id, evidence_id, start, end):
    row = _accepted_evidence(car.id, ownership.id, evidence_id)
    if not row or not row.captured_at or not start <= row.captured_at <= end:
        return None
    link = EvidenceLink.query.filter_by(car_id=car.id, evidence_id=row.id,
                                       subject_type="reported_concern", subject_id=concern_id,
                                       relationship_type="supports").first()
    return row if link else None


def protocol_projection(car, ownership, events=None, now=None):
    now = now or datetime.utcnow()
    events = _events(car, ownership) if events is None else events
    concerns = _scoped_concerns(car, ownership, events)
    history = _history(car, ownership)
    latest = {r.concern_id: r for r in history}
    items = []
    for concern_id in sorted(set(latest) | {c.id for c in concerns if c.status == "monitoring"}):
        row = latest.get(concern_id)
        state = row.state if row else "not_defined"
        if row and state in {"planned", "monitoring", "verified"} and _recurrence(events, concern_id, row.plan):
            state = "recurrence"
        if row and state == "verified":
            result = row.result or {}
            if not _support(car, ownership, concern_id, row.evidence_id,
                            datetime.fromisoformat(row.plan["started_at"]),
                            datetime.fromisoformat(result["observed_at"])):
                state = "evidence_required"
        items.append({
            "concern_id": concern_id, "version": row.version if row else 0,
            "client_visible": any(e.subject_type == "reported_concern" and e.subject_id == concern_id and e.visibility == "client" for e in events)
                or any(c.id == concern_id and c.reported_by == ownership.user_id and c.source == "client" for c in concerns),
            "state": state, "started_at": row.plan["started_at"] if row else None,
            "review_due_at": row.plan["review_due_at"] if row else None,
            "review_due": bool(row and now >= datetime.fromisoformat(row.plan["review_due_at"])),
            "minimum_km": row.plan["minimum_km"] if row else None,
            "minimum_hours": row.plan["minimum_hours"] if row else None,
            "verified_at": row.created_at.isoformat() if row and state == "verified" else None,
        })
    return items, history, concerns


def record_observation(*, car_id, concern_id, actor_user_id, expected_version, state, fields):
    if resolve_vehicle_authority(actor_user_id, car_id) not in {"advisor", "administrator"}:
        raise PermissionError("Advisor vehicle authority required.")
    car = Car.query.filter_by(id=car_id).with_for_update().first()
    ownership = CarOwnership.query.filter_by(car_id=car_id, is_active=True).first()
    if not car or not ownership:
        raise ObservationError("Active vehicle record required.")
    events = _events(car, ownership)
    items, history, concerns = protocol_projection(car, ownership, events)
    concern = next((c for c in concerns if c.id == concern_id), None)
    if concern is None:
        raise ObservationError("Concern is not attributed to this ownership.")
    prior = next((r for r in reversed(history) if r.concern_id == concern_id), None)
    effective = next((r["state"] for r in items if r["concern_id"] == concern_id), "not_defined")
    version = prior.version if prior else 0
    if version != expected_version:
        raise ObservationError("Observation changed. Reload before recording a decision.")
    now = datetime.utcnow()
    rationale = _text(fields.get("rationale"), "professional rationale")
    evidence = None
    result = None
    if state == "planned":
        if effective not in {"not_defined", "recurrence", "evidence_required", "escalated", "planned", "monitoring"}:
            raise ObservationError("A verified protocol cannot be restarted without new evidence of recurrence.")
        if concern.status == "resolved":
            raise ObservationError("A new protocol requires an active concern.")
        from services.vehicle_intelligence import calculate_vehicle_health
        if calculate_vehicle_health(car, ownership)["health_status"] == "critical":
            raise ObservationError("Critical review is required before any operating monitoring protocol.")
        due = _date(fields.get("review_due_at"), "review date and time (UTC)")
        hours = _int(fields.get("minimum_hours"), "minimum observation hours", 0, 87600)
        km = _int(fields.get("minimum_km"), "required operating distance", 1, 1000000)
        if due <= now or due < now + timedelta(hours=hours):
            raise ObservationError("Review must follow the prescribed minimum observation duration.")
        plan = dict(started_at=now.isoformat(), review_due_at=due.isoformat(),
                    system=concern.category, baseline=_text(fields.get("baseline"), "baseline finding"),
                    conditions=_text(fields.get("conditions"), "required operating conditions"),
                    method=_text(fields.get("method"), "verification method and completion criteria"),
                    escalation=_text(fields.get("escalation"), "escalation conditions"),
                    minimum_hours=hours, minimum_km=km,
                    baseline_km=_int(fields.get("baseline_km"), "documented starting odometer"),
                    technical_basis=_text(fields.get("technical_basis"), "technical basis for duration and mileage"))
    else:
        if not prior or state not in {"monitoring", "recurrence", "verified", "escalated"}:
            raise ObservationError("Define a protocol before recording its outcome.")
        plan = prior.plan
        if state == "monitoring" and effective not in {"planned", "monitoring"}:
            raise ObservationError("Review or restart the affected protocol first.")
        if state == "verified":
            if effective not in {"planned", "monitoring"}:
                raise ObservationError("Restart or review the outstanding protocol first.")
            from services.vehicle_intelligence import calculate_vehicle_health
            if calculate_vehicle_health(car, ownership)["health_status"] == "critical":
                raise ObservationError("Critical review is required; monitoring cannot grant reassurance.")
            if health_conflict_projection(car, ownership, events)["open_count"]:
                raise ObservationError("Reconcile outstanding conflicting evidence before verification.")
            start = datetime.fromisoformat(plan["started_at"])
            observed = _date(fields.get("observed_at"), "actual verification date/time (UTC)")
            end_km = _int(fields.get("end_km"), "observed ending odometer")
            if not start + timedelta(hours=plan["minimum_hours"]) <= observed <= now:
                raise ObservationError("The required operating observation interval is not established.")
            if end_km - plan["baseline_km"] < plan["minimum_km"]:
                raise ObservationError("Required operation is not established; elapsed time is insufficient.")
            if fields.get("symptom_result") != "confirmed_absent" or fields.get("conditions_met") != "yes":
                raise ObservationError("Confirm actual symptom-free operation in required conditions, not customer silence.")
            evidence_id = _int(fields.get("evidence_id"), "accepted evidence reference", 1)
            evidence = _support(car, ownership, concern.id, evidence_id, start, observed)
            if not evidence:
                raise ObservationError("Accepted concern-linked evidence with an actual capture date in the observation interval is required.")
            result = dict(observed_at=observed.isoformat(), end_km=end_km,
                          symptom_result="confirmed_absent", conditions_met=True,
                          procedure=_text(fields.get("procedure"), "actual verification procedure and findings"),
                          limitations=_text(fields.get("limitations"), "remaining limitations or documented absence"),
                          evidence_relevance=_text(fields.get("evidence_relevance"), "evidence relevance to operating conditions and mileage"),
                          evidence_reviewed_at=evidence.reviewed_at.isoformat(),
                          evidence_captured_at=evidence.captured_at.isoformat(),
                          evidence_reviewed_by=evidence.reviewed_by_user_id)
        elif effective == "verified" and state not in {"recurrence", "escalated"}:
            raise ObservationError("Record a new recurrence or escalation, not a silent reversal.")
    row = ObservationDecision(car_id=car.id, ownership_id=ownership.id, concern_id=concern.id,
                              version=version+1, state=state, plan=plan, result=result,
                              evidence_id=evidence.id if evidence else None,
                              actor_user_id=actor_user_id, rationale=rationale, created_at=now)
    db.session.add(row)
    db.session.flush()
    return row
