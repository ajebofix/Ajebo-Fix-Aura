"""
AURA — VEHICLE INTELLIGENCE ENGINE

Single source of truth for:
- Vehicle health interpretation
- Observed risk signals
- Maintenance record coverage
- Reported concerns (non-diagnostic)
- Calm professional guidance

PRINCIPLES:
- No diagnosis
- No repair instruction
- No panic language
- Conservative influence from user input
- No guessed maintenance interval semantics

PURE LOGIC ONLY:
- No Flask
- No permissions
- No database writes
"""

from datetime import datetime
from typing import Dict, List, Optional

from models import (
    VehicleEvent, Car, CarOwnership, CarFault, Consultation, VehicleAssessment,
    VehicleHealthSnapshot,
)
from services.health_evidence import (
    apply_review_gate, collect_health_evidence, review_freshness,
)
from services.health_temporal import latest_documented_status


# =====================================================
# INTERNAL CONFIGURATION (NON-USER FACING)
# =====================================================

FAULT_SEVERITY_WEIGHTS = {
    "critical": 20,
    "high": 12,
    "medium": 6,
    "low": 3,
}

MAX_PENALTIES = {
    "reported_concerns": 30,
    "driving_behavior": 15,
    "predictive_signals": 15,
}

SYSTEM_SIGNAL_TYPES = {
    "engine",
    "suspension",
    "transmission",
    "brake",
    "electrical",
    "cooling",
    "body_repair",
}


# =====================================================
# REPORTED CONCERNS (OBSERVATIONAL INPUT)
# =====================================================


def apply_reported_concern_penalty(car: Car, score: int) -> int:
    """
    Applies controlled influence from reported concerns.

    These are observations only.
    Severity is optional and handled defensively.
    """

    concerns = CarFault.query.filter_by(car_id=car.id).all()
    penalty = 0

    for concern in concerns:
        if getattr(concern, "status", None) == "resolved":
            continue

        severity = getattr(concern, "severity", None)
        penalty += FAULT_SEVERITY_WEIGHTS.get(severity, 3)

    penalty = min(penalty, MAX_PENALTIES["reported_concerns"])
    return max(score - penalty, 0)


# =====================================================
# CORE VEHICLE HEALTH INTERPRETATION
# =====================================================


def calculate_vehicle_health(
    car: Car, ownership: CarOwnership, *, for_review: bool = False,
    include_trace: bool = False, include_history: bool = False, trace_documents: bool = False
) -> Dict:
    """
    Produces interpreted vehicle health.
    Output is calm, conservative, and non-diagnostic.

    Maintenance timing is intentionally not calculated here. M6 removed the
    former generic 12,000 km shortcut; verified Maintenance Intelligence is the
    only production authority for due/overdue maintenance state.
    """

    score = 100
    observations: List[str] = []
    next_step: Optional[str] = None
    critical_flag = False

    # ---------------------------------
    # Mileage integrity
    # ---------------------------------

    current_mileage = resolve_current_mileage(car, ownership)

    if not current_mileage:
        score -= 10
        observations.append("Mileage data unavailable")
        next_step = "Update vehicle mileage to improve monitoring accuracy."

    # ---------------------------------
    # Maintenance record coverage
    # ---------------------------------

    services = VehicleEvent.query.filter_by(
        car_id=car.id,
        ownership_id=ownership.id,
        event_type="service",
        is_deleted=False,
    ).all()

    if not services:
        score -= 20
        observations.append("No maintenance history on record")
        next_step = next_step or "Initial maintenance review recommended."

    # M6 closeout: service-event mileage is historical evidence only. It is not
    # compared with a universal interval in this health engine. Due/overdue
    # timing comes exclusively from provenance-aware verified maintenance rules
    # evaluated by MaintenanceStateEngine.

    # ---------------------------------
    # System-detected signals
    # ---------------------------------

    system_events = VehicleEvent.query.filter(
        VehicleEvent.car_id == car.id,
        VehicleEvent.ownership_id == ownership.id,
        VehicleEvent.event_type.in_(SYSTEM_SIGNAL_TYPES),
        VehicleEvent.is_deleted.is_(False),
    ).all()

    if system_events:
        penalty = sum(
            FAULT_SEVERITY_WEIGHTS.get(getattr(e, "severity", None), 3)
            for e in system_events
        )
        penalty = min(penalty, MAX_PENALTIES["predictive_signals"])
        score -= penalty
        observations.append(f"{len(system_events)} system signal(s) detected")

    if any(getattr(e, "severity", None) == "critical" for e in system_events):
        critical_flag = True
        next_step = "Professional assessment advised."

    # ---------------------------------
    # Reported concerns (soft influence)
    # ---------------------------------

    before = score
    score = apply_reported_concern_penalty(car, score)

    if score < before:
        observations.append("Reported concerns influencing monitoring status")

    # ---------------------------------
    # Driving behavior (minor)
    # ---------------------------------

    behavior_events = VehicleEvent.query.filter_by(
        car_id=car.id,
        ownership_id=ownership.id,
        event_type="driver_behavior",
        is_deleted=False,
    ).all()

    if behavior_events:
        penalty = min(len(behavior_events) * 3, MAX_PENALTIES["driving_behavior"])
        score -= penalty
        observations.append("Driving behavior may increase wear risk")

    # ---------------------------------
    # Predictive indicators
    # ---------------------------------

    predictive_events = VehicleEvent.query.filter_by(
        car_id=car.id,
        ownership_id=ownership.id,
        event_type="prediction",
        is_deleted=False,
    ).all()

    if predictive_events:
        penalty = min(len(predictive_events) * 4, MAX_PENALTIES["predictive_signals"])
        score -= penalty
        observations.append("Predictive indicators detected")

    # ---------------------------------
    # Normalize & classify
    # ---------------------------------

    score = max(score, 0)

    if critical_flag:
        status = "critical"
        label = "Critical Review Required"
        next_step = next_step or "Immediate professional review recommended."

    elif score < 80:
        status = "attention"
        label = "Under Observation"
        next_step = next_step or "Scheduled review recommended."

    else:
        status = "healthy"
        label = "Stable"
        next_step = next_step or "Continue routine monitoring."

    assessment = (
        VehicleAssessment.query.join(Consultation)
        .filter(
            VehicleAssessment.car_id == car.id,
            Consultation.car_id == car.id,
            Consultation.ownership_id == ownership.id,
            VehicleAssessment.status == "finalized",
            VehicleAssessment.is_finalized.is_(True),
            VehicleAssessment.finalized_at.isnot(None),
            VehicleAssessment.finalized_by.isnot(None),
        )
        .order_by(VehicleAssessment.finalized_at.desc(), VehicleAssessment.id.desc())
        .first()
    )
    evidence = collect_health_evidence(car, ownership, assessment)
    now = datetime.utcnow()
    review = (
        VehicleHealthSnapshot.query.filter_by(
            car_id=car.id, ownership_id=ownership.id,
            triggered_by="advisor_health_review",
        )
        .order_by(VehicleHealthSnapshot.created_at.desc(), VehicleHealthSnapshot.id.desc())
        .first()
    )
    if evidence["critical"]:
        status = "critical"
    elif status == "healthy" and evidence["blockers"]:
        status = "attention"
    observations.extend(evidence["blockers"])
    candidate_status = status
    if not for_review:
        status, review_reason = apply_review_gate(status, review, evidence["token"], now)
        if review_reason:
            observations.append(review_reason)
    if status == "critical":
        label = "Critical Review Required"
        next_step = "Prompt professional review recommended."
    elif status == "attention":
        label = "Under Observation"
        next_step = "Professional follow-up assessment recommended."
    if evidence["conflicts"]["open_count"] and status == "attention":
        next_step = "Professional verification and evidence reconciliation recommended."
    freshness = review_freshness(review.review_due_at if review else None, now)
    if review is not None and (review.evidence_context or {}).get("token") != evidence["token"]:
        freshness = "review_required"
    if evidence["conflicts"]["open_count"]:
        freshness = "review_required"
    status_since = None
    if (
        review is not None and review.health_status == status
        and (review.evidence_context or {}).get("token") == evidence["token"]
    ):
        status_since = (review.evidence_context or {}).get("status_since")
    latest_snapshot = (
        VehicleHealthSnapshot.query.filter_by(car_id=car.id, ownership_id=ownership.id)
        .order_by(VehicleHealthSnapshot.created_at.desc(), VehicleHealthSnapshot.id.desc())
        .first()
    )
    from services.observation_readiness import exit_readiness
    readiness = exit_readiness(evidence=evidence, review=review, now=now,
                               candidate_status=candidate_status, has_service=bool(services),
                               has_mileage=bool(current_mileage))
    if status == "attention" and readiness["next_action"]:
        next_step = readiness["next_action"]
    result = {
        "observation_readiness": readiness,
        "evidence_reconciliation_required": bool(evidence["conflicts"]["open_count"]),
        "evidence_conflict_cases": evidence["conflicts"]["client_cases"],
        "last_documented_status_at": latest_documented_status(latest_snapshot, status, now),
        "latest_care_activity_at": evidence["latest_care_activity_at"],
        "latest_care_activity_source": evidence["latest_care_activity_source"],
        "latest_professional_care_at": evidence["latest_professional_care_at"],
        "latest_professional_care_source": evidence["latest_professional_care_source"],
        "last_assessed_at": assessment.finalized_at.isoformat() if assessment else None,
        "assessment_source": "Finalized professional assessment" if assessment else None,
        "status_since": status_since,
        "last_reviewed_at": review.created_at.isoformat() if review else None,
        "next_review_at": review.review_due_at.isoformat() if review and review.review_due_at else None,
        "evidence_freshness": freshness,
        "latest_evidence_at": evidence["latest_evidence_at"],
        "latest_evidence_recorded_at": evidence["latest_evidence_recorded_at"],
        "latest_evidence_source": evidence["latest_evidence_source"],
        "health_score": score,
        "health_status": status,
        "label": label,
        "risk_reasons": observations,
        "next_action": next_step,
        "generated_at": now.isoformat(),
    }
    if include_trace or for_review:
        from services.assessment_evidence_trace import build_assessment_trace, historical_traces, publish_trace
        trace, catalog = build_assessment_trace(car, ownership, evidence, result, review)
        visible_catalog = catalog if trace_documents else {k: v for k, v in catalog.items()
                                                             if not k.startswith("document:")}
        result["assessment_evidence"] = publish_trace(trace, visible_catalog)
        if include_history:
            result["assessment_evidence_history"] = historical_traces(car, ownership, visible_catalog)
        if for_review:
            evidence["assessment_trace_v1"] = trace
    if for_review:
        result["evidence_context"] = evidence
    return result


# =====================================================
# NEXT STEP TRANSLATION
# =====================================================


def get_next_action(health: Dict) -> Dict:
    return {
        "type": health.get("health_status"),
        "message": health.get("next_action"),
    }


# =====================================================
# UTILITIES
# =====================================================


def resolve_current_mileage(car: Car, ownership: CarOwnership) -> int:
    """
    Resolve the vehicle's present main-odometer reading.

    Car.current_mileage is authoritative when present. Historical event mileage
    is an odometer snapshot at the time of that event and must never pull the
    current odometer backwards. Legacy fallbacks are used only when the car has
    no current mileage recorded.
    """

    if car.current_mileage is not None:
        return car.current_mileage

    candidates = []

    if ownership and ownership.mileage_at_transfer is not None:
        candidates.append(ownership.mileage_at_transfer)

    latest_event = (
        VehicleEvent.query.filter(
            VehicleEvent.car_id == car.id,
            VehicleEvent.ownership_id == ownership.id,
            VehicleEvent.is_deleted.is_(False),
            VehicleEvent.mileage.isnot(None),
        )
        .order_by(VehicleEvent.mileage.desc())
        .first()
    )

    if latest_event and latest_event.mileage is not None:
        candidates.append(latest_event.mileage)

    return max(candidates, default=0)


# =====================================================
# CLIENT-FACING SUMMARY (A.J. RINA)
# =====================================================


def generate_rina_insight(car: Car, ownership: CarOwnership) -> str:
    health = calculate_vehicle_health(car, ownership)

    if health["health_status"] == "healthy":
        return "Available records indicate a Stable status. This is not a live vehicle reading or diagnosis."

    if health["health_status"] == "attention":
        return (
            "Your vehicle is under observation. "
            "Professional review may be needed to establish or update its recorded condition."
        )

    return (
        "Your vehicle requires professional attention. "
        "This does not indicate failure, but timely review is advised."
    )


# =====================================================
# BACKWARD COMPATIBILITY (V1 CONTRACT)
# =====================================================

VehicleIntelligenceService = apply_reported_concern_penalty
