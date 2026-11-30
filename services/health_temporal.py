"""Read-only, ownership-bounded dates; never health approval or diagnosis."""
from datetime import date, datetime, time, timezone

from services.health_evidence import utc_naive


def _instant(value):
    if isinstance(value, datetime):
        return utc_naive(value)
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    return None


def _latest(candidates, now):
    eligible = [item for item in candidates
                if _instant(item[0]) is not None and _instant(item[0]) <= utc_naive(now)]
    return max(eligible, key=lambda item: (_instant(item[0]), item[1] is not None)) if eligible else None


def _fields(prefix, candidate):
    return {
        prefix + "_at": candidate[0].isoformat() if candidate else None,
        prefix + "_recorded_at": candidate[1].isoformat() if candidate and candidate[1] else None,
        prefix + "_source": candidate[2] if candidate else None,
    }


def latest_documented_status(snapshot, current_status, now):
    """The latest matching snapshot is an observation, not continuity proof."""
    if snapshot is None or snapshot.health_status != current_status:
        return None
    when = _instant(snapshot.created_at)
    if when is None or when > utc_naive(now):
        return None
    return snapshot.created_at.isoformat()


def project_care_dates(*, car, ownership, assessment, events, concerns, actions, outcomes):
    from models import Consultation, TreatmentPlan
    from evidence.models import VehicleEvidence

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    activity, reviewed, professional = [], [], []
    visible = [e for e in events if e.car_id == car.id and e.ownership_id == ownership.id
               and not e.is_deleted and e.visibility == "client"]
    concern_ids = {e.subject_id for e in visible if e.subject_type == "reported_concern"}
    action_ids = {e.subject_id for e in visible if e.subject_type == "treatment_action"}
    plan_ids = {e.subject_id for e in visible if e.subject_type == "treatment_plan"}
    outcome_ids = {e.data.get("outcome_id") for e in visible
                   if e.event_type == "treatment.outcome_recorded" and isinstance(e.data, dict)
                   and isinstance(e.data.get("outcome_id"), int)}
    consultations = Consultation.query.filter_by(car_id=car.id, ownership_id=ownership.id).all()
    consultation_ids = {c.id for c in consultations}
    for plan in TreatmentPlan.query.filter_by(car_id=car.id).all():
        if plan.consultation_id in consultation_ids:
            plan_ids.add(plan.id)
    if assessment:
        item = (assessment.finalized_at, None, "Formal assessment finalization")
        reviewed.append(item)
        activity.append(item)
        professional.append(item)
    for consultation in consultations:
        if consultation.started_at:
            activity.append((consultation.started_at, None, "Consultation started"))
        if consultation.status == "completed" and consultation.completed_at:
            item = (consultation.completed_at, None, "Consultation completed")
            activity.append(item)
            if consultation.advisor_id is not None:
                professional.append(item)
    labels = {
        "concern.reported": "Concern reported",
        "concern.review_started": "Concern review started",
        "concern.monitoring_started": "Concern monitoring started",
        "concern.resolved": "Concern closure recorded",
        "concern.reopened": "Concern reopened",
        "consultation.started": "Consultation started",
        "consultation.completed": "Consultation completed",
        "assessment.finalized": "Assessment finalization recorded",
        "treatment_action.started": "Treatment started",
        "treatment_action.completed": "Treatment completed",
        "treatment.outcome_recorded": "Treatment outcome recorded",
        "service": "Maintenance record",
    }
    for e in visible:
        if e.event_type in labels:
            activity.append((e.occurred_at or e.event_date, e.recorded_at, labels[e.event_type]))
        if e.event_type in {"concern.review_started", "concern.monitoring_started", "concern.resolved"} and e.actor_authority in {"advisor", "administrator"} and e.actor_user_id:
            professional.append((e.occurred_at, e.recorded_at, labels[e.event_type]))
    for e in events:
        if e.car_id == car.id and e.ownership_id == ownership.id and not e.is_deleted and e.visibility is None and e.event_type == "service":
            activity.append((e.occurred_at or e.event_date, e.recorded_at, "Historical maintenance record"))
    for concern in concerns:
        owner_report = (concern.reported_by == ownership.user_id and concern.reported_at
                        and _instant(concern.reported_at) >= _instant(ownership.start_date))
        if concern.car_id != car.id or not (concern.id in concern_ids or owner_report):
            continue
        activity.append((concern.reported_at, None, "Concern reported"))
        if concern.reviewed_by and concern.reviewed_at:
            item = (concern.reviewed_at, None, "Professional concern review")
            activity.append(item)
            professional.append(item)
        if concern.resolved_by and concern.resolved_at:
            activity.append((concern.resolved_at, None, "Concern closure recorded"))
    safe_actions = {a.id for a in actions if a.car_id == car.id and a.visibility == "client"
                    and (a.treatment_plan_id in plan_ids or a.id in action_ids)}
    for action in actions:
        if action.id not in safe_actions:
            continue
        activity.append((action.started_at, None, "Treatment started"))
        if action.status == "completed":
            activity.append((action.completed_at, None, "Treatment completed"))
    for outcome in outcomes:
        if outcome.car_id != car.id or outcome.visibility != "client":
            continue
        if not (outcome.id in outcome_ids or
                (outcome.treatment_plan_id in plan_ids and
                 (outcome.treatment_action_id is None or outcome.treatment_action_id in safe_actions))):
            continue
        activity.append((outcome.observed_at, outcome.created_at, "Treatment outcome observation"))
        if outcome.recorded_by_user_id and outcome.provenance_kind in {"reviewed_evidence", "professional_observation"} and outcome.progression_direction != "insufficient_evidence":
            reviewed.append((outcome.observed_at, outcome.created_at, "Professionally recorded treatment outcome"))
            professional.append((outcome.created_at, None, "Professional outcome recorded"))
    review_events = {}
    for e in sorted(visible, key=lambda row: (_instant(row.recorded_at) or datetime.min, row.id)):
        if e.event_type == "evidence.reviewed" and e.subject_type == "vehicle_evidence":
            review_events[e.subject_id] = e
    if review_events:
        rows = VehicleEvidence.query.filter(
            VehicleEvidence.id.in_(tuple(review_events)),
            VehicleEvidence.car_id == car.id,
            VehicleEvidence.visibility == "client",
            VehicleEvidence.review_status == "accepted",
            VehicleEvidence.storage_state == "available",
            VehicleEvidence.deleted_at.is_(None),
        ).all()
        for row in rows:
            event = review_events[row.id]
            if event.new_state != "accepted" or not row.reviewed_by_user_id or not row.reviewed_at:
                continue
            item = (row.reviewed_at, event.recorded_at, "Accepted evidence review")
            reviewed.append(item)
            professional.append(item)
            activity.append(item)
    return {
        **_fields("latest_care_activity", _latest(activity, now)),
        **_fields("latest_evidence", _latest(reviewed, now)),
        **_fields("latest_professional_care", _latest(professional, now)),
    }
