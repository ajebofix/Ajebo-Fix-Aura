from datetime import datetime
from zoneinfo import ZoneInfo
import json
import hashlib
from extensions import db
from models_professional_assessment import AssessmentFinding, AssessmentReportSnapshot, AssessmentReportVersion
from evidence.models import VehicleEvidence
from services.assessment_systems import SYSTEMS, STATES, FINDING_TYPES, system_states
from services.assessment_risk_engine import calculate_assessment_risk
from models import CarOwnership
from models import User
from models_assessment_addendum import VehicleAssessmentAddendum

# =====================================================
# VEHICLE ASSESSMENT REPORT BUILDER
# =====================================================
# IMPORTANT:
# - Read-only builder
# - NO database writes
# - NO HTML
# - NO PDF
# - NO pricing
# - NO diagnosis
# - Finalized assessment content is never rewritten by addenda
# =====================================================


class AssessmentNotFinalizedError(Exception):
    pass


def _advisor_display(user):
    if not user:
        return None
    return (
        getattr(user, "full_name", None)
        or getattr(user, "name", None)
    )


def build_assessment_report(*, assessment, use_snapshot=True, draft_preview=False):
    """Build the owner-safe report for one finalized VehicleAssessment.

    Client-visible corrections/addenda are appended after the original report.
    Advisor/internal addenda are deliberately excluded from this shared report
    surface so owner authorization cannot expose restricted professional notes.
    """

    if not assessment.is_finalized and not draft_preview:
        raise AssessmentNotFinalizedError(
            "Assessment must be finalized before generating report."
        )

    preliminary = not assessment.is_finalized and draft_preview
    car = assessment.car

    ownership = CarOwnership.query.filter_by(
        car_id=assessment.car_id,
        is_active=True,
    ).first()

    consultation = assessment.consultation

    advisor = None
    if assessment.finalized_by or (draft_preview and assessment.advisor_id):
        advisor = User.query.get(assessment.finalized_by or assessment.advisor_id)

    from services.assessment_protocol import safe_summary, incorporate_coverage
    protocol = safe_summary(assessment.id)
    risk = incorporate_coverage(calculate_assessment_risk(assessment),protocol)

    if preliminary:
        risk = dict(risk, score=None, label=("PROVISIONAL - " + risk["label"] if risk["level"] != "healthy" else "ASSESSMENT IN PROGRESS"))

    recorded_on = assessment.created_at
    title_page = {
        "powered_by": "Ajebo Fix",
        "issued_date": datetime.now(ZoneInfo("Africa/Lagos")) if preliminary else assessment.finalized_at,
        "assessment_date": recorded_on.date().isoformat() if recorded_on else None,
        "location": assessment.assessment_location,
        "scope": assessment.assessment_scope,
        "limitations": assessment.assessment_limitations,
        "professional": _advisor_display(advisor),
        "vehicle_vin": assessment.vin,
        "engine_number": assessment.engine_number,
        "current_mileage": assessment.mileage_at_assessment,
    }

    vehicle_overview = {
        "brand": car.brand,
        "model": car.model,
        "year": car.year,
        "engine_type": assessment.engine_type or getattr(car, "engine_type", None),
        "transmission": assessment.transmission or getattr(car, "transmission_type", None),
        "usage_pattern": assessment.usage_pattern,
        "ownership_duration": (
            ((assessment.finalized_at or assessment.created_at) - ownership.start_date).days
            if ownership and ownership.start_date
            else None
        ),
    }

    current_health_status = {
        "engine_system": assessment.engine_status,
        "transmission_system": assessment.transmission_status,
        "suspension_and_steering": assessment.suspension_status,
        "electrical_and_controls": assessment.electrical_status,
        "cooling_and_lubrication": assessment.cooling_status,
    }

    identified_risks = []
    for item in getattr(assessment, "risks", []) or []:
        identified_risks.append(
            {
                "description": item.description,
                "likely_cause": item.likely_cause,
                "potential_consequence": item.consequence_if_ignored,
            }
        )

    immediate = []
    monitoring = []
    preventive = []

    for item in getattr(assessment, "risks", []) or []:
        if item.urgency == "immediate":
            immediate.append(item.description)
        elif item.urgency == "monitoring":
            monitoring.append(item.description)
        elif item.urgency == "preventive":
            preventive.append(item.description)

    urgency_classification = {
        "immediate_attention": immediate,
        "monitoring_closely": monitoring,
        "preventive_recommendations": preventive,
    }

    cost_vs_consequence = {
        "summary": assessment.cost_consequence_analysis
    }

    treatment_paths = []
    for option in getattr(assessment, "treatment_options", []) or []:
        treatment_paths.append(
            {
                "option_code": option.option_code,
                "title": option.title,
                "description": option.description,
            }
        )

    professional_recommendation = {
        "statement": getattr(assessment, "professional_recommendation", None),
        "recommended_option": getattr(assessment, "recommended_option", None),
        "advisor": _advisor_display(advisor),
    }

    addenda = []
    client_addenda = (
        VehicleAssessmentAddendum.query.filter_by(
            assessment_id=assessment.id,
            visibility="client",
        )
        .order_by(
            VehicleAssessmentAddendum.created_at.asc(),
            VehicleAssessmentAddendum.id.asc(),
        )
        .all()
    )
    for addendum in client_addenda:
        addenda.append(
            {
                "id": addendum.id,
                "category": addendum.category,
                "reason": addendum.reason,
                "statement": addendum.client_text,
                "created_at": addendum.created_at,
                "advisor": _advisor_display(addendum.creator),
            }
        )

    findings = []
    for row in AssessmentFinding.query.filter_by(assessment_id=assessment.id, visibility="client", disclosure_confirmed=True).order_by(AssessmentFinding.id):
        from models_professional_assessment import AssessmentEntry
        from services.assessment_field import available
        evidence_ids = list(dict.fromkeys(([row.evidence_id] if row.evidence_id else []) +
            [link.evidence_id for link in AssessmentEntry.query.filter_by(assessment_id=assessment.id, kind='attachment', finding_id=row.id).all() if link.evidence_id]))
        refs = []
        for evidence_id in evidence_ids:
            evidence = db.session.get(VehicleEvidence, evidence_id)
            if available(evidence, assessment.car_id) and evidence.visibility == "client" and evidence.review_status == "accepted":
                refs.append(f"Evidence #{evidence.id} ({evidence.evidence_type})")
        evidence_ref = ", ".join(refs) or None
        from services.assessment_illustrations import references
        findings.append({"photos":references(assessment,row), "system": SYSTEMS[row.system], "classification": FINDING_TYPES[row.classification], "area": row.body_area, "statement": row.statement, "kind": row.evidence_kind, "measurement": row.measurement, "recommendation": row.recommendation, "restoration_options": row.restoration_options, "provider": row.provider, "priority": row.priority, "recorded_at": row.created_at.isoformat(), "evidence": evidence_ref})
    report = {
        "illustration_count": sum(len(f.get("photos",[])) for f in findings),
        "protocol": protocol,
        "reference": f"AF-VHR-{assessment.id:08d}-" + ("PRELIM" if preliminary else "V1"),
        "preliminary": preliminary,
        "systems": {SYSTEMS[key]: STATES[value] for key, value in system_states(assessment).items()},
        "findings": findings,
        "meta": {
            "assessment_id": assessment.id,
            "consultation_id": consultation.id if consultation else None,
            "car_id": car.id,
        },
        "title_page": title_page,
        "vehicle_overview": vehicle_overview,
        "current_health_status": current_health_status,
        "risk": risk,
        "identified_risks": identified_risks,
        "urgency_classification": urgency_classification,
        "cost_vs_consequence": cost_vs_consequence,
        "treatment_paths": treatment_paths,
        "professional_recommendation": professional_recommendation,
        "addenda": addenda,
    }

    if use_snapshot and not preliminary:
        snapshot = db.session.get(AssessmentReportSnapshot, assessment.id)
        if snapshot:
            report = dict(snapshot.payload)
            report["title_page"] = dict(report["title_page"])
            issued = report["title_page"].get("issued_date")
            report["title_page"]["issued_date"] = datetime.fromisoformat(issued) if issued else None
            report["addenda"] = addenda
    if preliminary:
        report["version"] = report["reference"] + "-" + title_page["issued_date"].strftime("%Y%m%d-%H%M%S-%f")
        return report
    report["version"] = report["reference"] + "-A" + hashlib.sha256(",".join(str(item["id"]) for item in addenda).encode()).hexdigest()[:12]
    return report


def freeze_assessment_report(assessment):
    """Capture original disclosure content in the finalization transaction."""
    report = build_assessment_report(assessment=assessment, use_snapshot=False)
    report["addenda"] = []
    payload = json.loads(json.dumps(report, default=lambda value: value.isoformat()))
    db.session.add(AssessmentReportSnapshot(assessment_id=assessment.id, payload=payload))
    db.session.flush()
    archive_current_report(assessment)


def archive_current_report(assessment):
    """Persist actual PDF bytes for each client-visible version; never overwrite."""
    if not db.session.get(AssessmentReportSnapshot, assessment.id):
        return
    from services.assessment_report_pdf import build_assessment_pdf
    report = build_assessment_report(assessment=assessment)
    key = (assessment.id, report["version"])
    if db.session.get(AssessmentReportVersion, key):
        return
    pdf = build_assessment_pdf(report=report)
    db.session.add(AssessmentReportVersion(assessment_id=assessment.id, version=report["version"],
                                           pdf=pdf, sha256=hashlib.sha256(pdf).hexdigest()))
