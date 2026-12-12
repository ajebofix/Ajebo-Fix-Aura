"""Evidence gates for record-based vehicle health; no diagnosis or writes."""

import hashlib
import json
from datetime import timezone


def apply_reassurance_guard(
    status: str, *, has_finalized_assessment: bool, has_open_concerns: bool
) -> tuple[str, str | None]:
    if status != "healthy":
        return status, None
    if not has_finalized_assessment:
        return "attention", "No finalized professional assessment is recorded."
    if has_open_concerns:
        return "attention", "Reported concerns remain unresolved."
    return status, None


def utc_naive(value):
    if value is None:
        return None
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def review_freshness(due_at, now):
    if due_at is None:
        return "unknown"
    return "review_required" if utc_naive(due_at) <= utc_naive(now) else "within_review_window"


def verified_action_outcome(action, outcomes):
    """Only action-linked, subsequent professional resolution supports closure."""
    if action.completed_at is None:
        return False
    applicable = [
        row for row in outcomes
        if row.treatment_action_id == action.id
        and row.treatment_plan_id == action.treatment_plan_id
        and row.observed_at is not None
        and utc_naive(row.observed_at) >= utc_naive(action.completed_at)
    ]
    if not applicable:
        return False
    latest = max(utc_naive(row.observed_at) for row in applicable)
    return all(
        row.progression_direction == "resolved"
        and row.provenance_kind in {"reviewed_evidence", "professional_observation"}
        for row in applicable if utc_naive(row.observed_at) == latest
    )


def apply_review_gate(status, review, token, now):
    """Require a fresh advisor review tied to the same evidence for Stable.

    A review may increase caution but may never override stronger evidence.
    """
    rank = {"healthy": 0, "attention": 1, "critical": 2}
    if review is not None and review.reviewed_by_user_id is not None:
        if rank.get(review.health_status, -1) > rank[status]:
            return review.health_status, "Recorded professional review requires attention."
    if status != "healthy":
        return status, None
    if review is None or review.reviewed_by_user_id is None:
        return "attention", "Overall health review is awaiting advisor approval."
    if review.health_status != "healthy" or (review.evidence_context or {}).get("token") != token:
        return "attention", "Supporting records changed after the previous review."
    if review_freshness(review.review_due_at, now) != "within_review_window":
        return "attention", "The documented review window has expired or is unknown."
    return status, None


def collect_health_evidence(car, ownership, assessment):
    """Collect existing records without exposing internal prose to clients."""
    from models import CarFault, VehicleEvent
    from treatment.models import TreatmentAction, TreatmentOutcome

    concerns = CarFault.query.filter_by(car_id=car.id).order_by(CarFault.id).all()
    events = VehicleEvent.query.filter_by(
        car_id=car.id, ownership_id=ownership.id, is_deleted=False
    ).order_by(VehicleEvent.id).all()
    actions = TreatmentAction.query.filter_by(car_id=car.id).order_by(TreatmentAction.id).all()
    outcomes = TreatmentOutcome.query.filter_by(car_id=car.id).order_by(TreatmentOutcome.id).all()

    def iso(value):
        return value.isoformat() if value is not None else None

    from services.assessment_systems import SYSTEMS, UNKNOWN, system_states
    from models_professional_assessment import AssessmentReportSnapshot
    from extensions import db
    professional = bool(assessment and db.session.get(AssessmentReportSnapshot, assessment.id))
    systems = (
        [getattr(assessment, name) for name in (
            "engine_status", "transmission_status", "suspension_status",
            "electrical_status", "cooling_status",
        )] if assessment else []
    )
    if professional:
        systems = list(system_states(assessment).values())
    incomplete = professional and any(value in UNKNOWN for value in systems)
    risks = sorted((row.id, row.urgency) for row in assessment.risks) if assessment else []
    refs = {
        "assessment": [assessment.id, iso(assessment.finalized_at), systems, risks] if assessment else None,
        "concerns": [[row.id, row.status, iso(row.reported_at), iso(row.reviewed_at), iso(row.resolved_at)] for row in concerns],
        "events": [[row.id, row.event_type, row.severity, iso(row.resolved_at), iso(row.occurred_at), iso(row.recorded_at), row.correction_of_event_id, row.new_state] for row in events],
        "actions": [[row.id, row.status, iso(row.completed_at)] for row in actions],
        "outcomes": [[row.id, row.treatment_action_id, row.progression_direction, row.provenance_kind, iso(row.observed_at)] for row in outcomes],
    }
    blockers = []
    if not assessment:
        blockers.append("No finalized professional assessment is recorded.")
    elif any(value != "healthy" for value in systems) or any(urgency == "monitoring" for _, urgency in risks):
        blockers.append("The finalized assessment contains findings requiring review.")
    if incomplete:
        blockers.append("Professional inspection coverage remains incomplete.")
    if assessment and any(
        row.event_type == "assessment.corrected"
        and utc_naive(row.occurred_at) is not None
        and utc_naive(row.occurred_at) >= utc_naive(assessment.finalized_at)
        for row in events
    ):
        blockers.append("Assessment corrections require a reconciled professional assessment.")
    if any(row.status != "resolved" for row in concerns):
        blockers.append("Reported concerns remain unresolved.")
    if any(row.status == "completed" and not verified_action_outcome(row, outcomes) for row in actions):
        blockers.append("Post-repair outcome verification remains outstanding.")
    if any(row.status in {"planned", "scheduled", "in_progress", "deferred"} for row in actions):
        blockers.append("Recorded treatment actions remain open.")
    from services.evidence_conflicts import health_conflict_projection
    conflicts = health_conflict_projection(car, ownership, events)
    if conflicts["fingerprint"]:
        refs["evidence_conflicts"] = conflicts["fingerprint"]
    if conflicts["open_count"]:
        blockers.append("Conflicting or recurring evidence requires professional reconciliation.")
    from services.observation_protocol import protocol_projection
    protocols, _, _ = protocol_projection(car, ownership, events)
    if protocols:
        refs["observation_protocols"] = [[p["concern_id"], p["version"], p["state"]] for p in protocols]
    if any(p["state"] != "verified" for p in protocols):
        blockers.append("Observation protocol verification remains outstanding.")
    from services.health_temporal import project_care_dates
    temporal = project_care_dates(
        car=car, ownership=ownership, assessment=assessment, events=events,
        concerns=concerns, actions=actions, outcomes=outcomes,
    )
    return {
        "token": hashlib.sha256(json.dumps(refs, sort_keys=True).encode()).hexdigest(),
        "refs": refs,
        "blockers": blockers,
        "incomplete_inspection": incomplete,
        "critical": "critical" in systems or any(urgency == "immediate" for _, urgency in risks),
        "conflicts": conflicts,
        "protocols": protocols,
        **temporal,
    }
