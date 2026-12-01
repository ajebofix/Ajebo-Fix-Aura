# admin/routes.py

from flask import (
    Blueprint,
    request,
    render_template,
    flash,
    redirect,
    url_for,
    Response,
    abort,
)
from flask_login import login_required, current_user
from evidence.access_scope import reviewed_documents_visible
from datetime import datetime, timedelta

from models import (
    AccessCode,
    CarDriver,
    VehicleAssessmentTreatmentOption,
    db,
    User,
    Car,
    CarOwnership,
    VehicleEvent,
    CarFault,
    Consultation,
    VehicleAssessment,
    VehicleAssessmentRisk,
    ConversationRecord,
    TreatmentPlan,
    VehicleHealthAlert,
    VehicleHealthSnapshot,
    AdvisorNote,
    VehicleDTC,
)

from intelligence.vin_decoder import VINDecoderService
from intelligence.dtc_decoder import DTCDecoderService

from services import whatsapp
from services.vehicle_intelligence import calculate_vehicle_health
from .utils import advisor_required
from services.consultation_guard import require_active_consultation
from services.reported_concern_capture import (
    ConcernCaptureError,
    record_advisor_reported_concern,
)
from services.assessment_report_builder import build_assessment_report
from services.assessment_risk_engine import calculate_assessment_risk
from services.rina_escalation_engine import RinaEscalationEngine
from services.rina_action_suggestions import RinaCareGuidanceEngine
from services.rina_alert_awareness_service import RinaCareContextService
from services.priority_scoring import PriorityScoringEngine
from services.care_pathways import (
    CARE_PLAN_LABELS,
    has_priority_access,
    has_preventive_coverage,
)

from services.feature_gateways import (
    has_feature,
    FEATURE_EMERGENCY_REVIEW,
    FEATURE_PRIORITY_COORDINATION,
    FEATURE_PRIORITY_SCHEDULING,
    FEATURE_PROACTIVE_REMINDERS,
    FEATURE_PREVENTIVE_TRACKING,
)

from io import BytesIO
import hashlib
from sqlalchemy import (
    func,
    or_,
)

from services.alert_service import AlertService
from services.alert_history import AlertHistoryService, alert_time
from services.client_onboarding import ClientOnboardingService
from security.access import require_vehicle_access, resolve_vehicle_authority
from historical_ingestion.episode_status import historical_episode_status_views
from historical_ingestion.service import historical_source_summaries
import uuid


# =====================================================
# BLUEPRINT
# =====================================================

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")
admin_bp.app_template_filter("alert_time")(alert_time)

# admin_assessments_bp = Blueprint(
#     "admin_assessments",
#     __name__,
#     url_prefix="/admin/assessments",
# )

# =====================================================
# CLINICAL DISCLAIMER
# =====================================================

CLINICAL_DISCLAIMER = (
    "Information shown reflects reported observations and professional monitoring. "
    "It does not represent a mechanical diagnosis. "
    "All interpretations are provided by Ajebo Fix advisors."
)


# =====================================================
# SAFE OWNER DISPLAY
# =====================================================


def get_owner_display(user):
    if not user:
        return "—"

    return (
        getattr(user, "full_name", None)
        or getattr(user, "name", None)
        or getattr(user, "email", None)
        or "—"
    )


# =====================================================
# ADMIN DASHBOARD (TEMPLATE-SAFE)
# =====================================================


@admin_bp.route("/dashboard", methods=["GET"])
@login_required
@advisor_required
def admin_dashboard():
    """
    Advisor dashboard — authoritative overview
    """

    total_events = VehicleEvent.query.count()
    archived_events = VehicleEvent.query.filter(
        VehicleEvent.is_deleted.is_(True)
    ).count()

    stats = {
        "clients": User.query.filter(User.role == "user").count(),
        "vehicles": Car.query.count(),
        "active_assignments": CarOwnership.query.filter_by(is_active=True).count(),
        "events": {
            "total": total_events,
            "active": total_events - archived_events,
            "archived": archived_events,
        },
    }

    high_priority = []

    cars = Car.query.all()

    for car in cars:

        ownership = CarOwnership.query.filter_by(
            car_id=car.id,
            is_active=True,
        ).first()

        if not ownership:
            continue

        priority = PriorityScoringEngine.calculate(
            car,
            ownership,
        )

        if priority["score"] >= 60:

            high_priority.append(
                {
                    "car": car,
                    "priority": priority,
                }
            )

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        high_priority=high_priority,
        disclaimer=CLINICAL_DISCLAIMER,
    )


# =====================================================
# ADMIN — UNIFIED CLIENT REGISTRY
# =====================================================


@admin_bp.route("/clients")
@login_required
@advisor_required
def admin_clients():
    """All owner accounts, including clients still completing onboarding."""

    registry = {
        user.id: {
            "client": user,
            "vehicles": [],
            "priority": 0,
            "active_concerns": 0,
            "account_status": ClientOnboardingService.account_status(user),
        }
        for user in User.query.filter_by(role="user").all()
    }

    ownerships = CarOwnership.query.filter_by(is_active=True).all()

    for ownership in ownerships:
        user = ownership.user
        if user.id not in registry:
            continue

        car = ownership.car
        priority = PriorityScoringEngine.calculate(car, ownership)

        registry[user.id]["vehicles"].append(car)
        registry[user.id]["priority"] = max(
            registry[user.id]["priority"],
            priority["score"],
        )

        concerns = CarFault.query.filter(
            CarFault.car_id == car.id,
            CarFault.status != "resolved",
        ).count()
        registry[user.id]["active_concerns"] += concerns

    clients = list(registry.values())
    clients.sort(
        key=lambda item: (
            item["priority"],
            item["client"].created_at or datetime.min,
        ),
        reverse=True,
    )

    critical_clients = len([item for item in clients if item["priority"] >= 80])
    high_clients = len([item for item in clients if item["priority"] >= 60])

    return render_template(
        "admin/client_registry.html",
        clients=clients,
        critical_clients=critical_clients,
        high_clients=high_clients,
        disclaimer=CLINICAL_DISCLAIMER,
    )


# =====================================================
# ADMIN — FLEET HEALTH (STATUS NORMALIZED)
# =====================================================


@admin_bp.route("/cars/<int:car_id>/health/review", methods=["POST"])
@login_required
@advisor_required
def admin_review_vehicle_health(car_id):
    """Append a professional review; never authorize an unsupported upgrade."""
    if resolve_vehicle_authority(current_user.id, car_id) not in {"advisor", "administrator"}:
        abort(403)
    car = Car.query.filter_by(id=car_id).with_for_update().first_or_404()
    ownership = CarOwnership.query.filter_by(car_id=car.id, is_active=True).first_or_404()
    reason = (request.form.get("reason") or "").strip()
    try:
        due = datetime.strptime(request.form.get("review_due_at") or "", "%Y-%m-%d")
    except ValueError:
        flash("A documented next review date is required.", "error")
        return redirect(url_for("admin.view_vehicle", car_id=car_id))
    if not reason or len(reason) > 2000 or due <= datetime.utcnow():
        flash("Enter a review rationale and a future review date.", "error")
        return redirect(url_for("admin.view_vehicle", car_id=car_id))
    candidate = calculate_vehicle_health(car, ownership, for_review=True)
    requested = request.form.get("health_status")
    rank = {"healthy": 0, "attention": 1, "critical": 2}
    if requested not in rank:
        abort(400)
    if rank[requested] < rank[candidate["health_status"]]:
        flash("The recorded evidence does not support that reassuring status.", "error")
        return redirect(url_for("admin.view_vehicle", car_id=car_id))
    previous = calculate_vehicle_health(car, ownership)
    evidence = candidate["evidence_context"]
    evidence["previous_status"] = previous["health_status"]
    evidence["new_status"] = requested
    reviewed_at = datetime.utcnow()
    trace = evidence.get("assessment_trace_v1")
    if trace is not None:
        trace["review_window"] = "within_review_window"
        trace["next_review_at"] = due.isoformat()
        if requested != candidate["health_status"]:
            trace["reasons"].append({"code": "professional_caution",
                "reason": "The professional review recorded a more cautious status.",
                "keys": [], "limited": True})
    evidence["status_since"] = (
        previous["status_since"] if previous["health_status"] == requested and previous["status_since"]
        else reviewed_at.isoformat()
    )
    db.session.add(VehicleHealthSnapshot(
        car_id=car.id, ownership_id=ownership.id,
        health_score=candidate["health_score"], health_status=requested,
        reasons=candidate["risk_reasons"], triggered_by="advisor_health_review",
        evidence_context=evidence, reviewed_by_user_id=current_user.id,
        review_due_at=due, review_reason=reason, created_at=reviewed_at,
    ))
    db.session.commit()
    flash("Professional health review recorded.", "success")
    return redirect(url_for("admin.view_vehicle", car_id=car_id))


@admin_bp.route("/fleet/health", methods=["GET"])
@login_required
@advisor_required
def admin_fleet_health():
    """
    Clinical fleet overview.
    Buckets are UI-safe and independent of raw engine output.
    """

    STATUS_BUCKET_MAP = {
        "healthy": "green",
        "attention": "amber",
        "critical": "red",
        "unknown": "amber",
    }

    grouped = {
        "green": [],
        "amber": [],
        "red": [],
    }

    cars = Car.query.all()

    for car in cars:
        ownership = CarOwnership.query.filter_by(
            car_id=car.id,
            is_active=True,
        ).first()

        owner_name = get_owner_display(ownership.user if ownership else None)

        active_concerns = CarFault.query.filter(
            CarFault.car_id == car.id,
            CarFault.status != "resolved",
        ).count()

        if ownership:
            health = calculate_vehicle_health(car, ownership)
            priority = PriorityScoringEngine.calculate(
                car,
                ownership,
            )
        else:
            health = {
                "health_status": "unknown",
                "risk_reasons": ["No active care assignment"],
                "next_action": "Assign vehicle to Ajebo Fix advisor",
            }

            priority = {"band": "moderate", "score": 0, "reasons": []}

        bucket = STATUS_BUCKET_MAP.get(health.get("health_status"), "amber")

        grouped[bucket].append(
            {
                "id": car.id,
                "vehicle": car.display_name,
                "owner_name": owner_name,
                "current_mileage": car.current_mileage,
                "health_status": health.get("health_status"),
                "last_assessed_at": health.get("last_assessed_at"),
                "evidence_freshness": health.get("evidence_freshness", "unknown"),
                "risk_reasons": health.get("risk_reasons", []),
                "next_action": health.get("next_action"),
                "active_concerns": active_concerns,
                "priority": priority,
            }
        )

        for bucket in grouped.values():

            bucket.sort(
                key=lambda x: x["priority"]["score"],
                reverse=True,
            )

    summary = {
        "total": sum(len(v) for v in grouped.values()),
        "green": len(grouped["green"]),
        "amber": len(grouped["amber"]),
        "red": len(grouped["red"]),
    }

    return render_template(
        "admin/fleet_health.html",
        grouped=grouped,
        summary=summary,
        disclaimer=CLINICAL_DISCLAIMER,
    )


# =====================================================
# ✅ ADMIN — REPORTED CONCERNS (FIXED & CANONICAL)
# =====================================================


@admin_bp.route("/concerns", methods=["GET"])
@login_required
@advisor_required
def admin_reported_concerns():
    """
    Canonical admin concerns view.
    Supports optional filtering by car_id.
    """

    car_id = request.args.get("car_id", type=int)

    query = CarFault.query.filter(CarFault.status != "resolved")

    if car_id:
        query = query.filter(CarFault.car_id == car_id)

    faults = query.order_by(CarFault.created_at.desc()).all()

    car = Car.query.get(car_id) if car_id else None

    return render_template(
        "admin/concerns.html",
        faults=faults,  # ✅ MATCHES TEMPLATE
        car=car,
        disclaimer=CLINICAL_DISCLAIMER,
    )


# =====================================================
# ADMIN — FAULTS (ALIAS → CONCERNS)
# =====================================================


@admin_bp.route("/faults", methods=["GET"])
@login_required
@advisor_required
def admin_faults_alias():
    """
    Backward-compatible alias for /admin/concerns
    """
    return redirect(url_for("admin.admin_reported_concerns"))


# =====================================================
# ADMIN — VEHICLE CONCERNS
# =====================================================


@admin_bp.route("/cars/<int:car_id>/concerns", methods=["GET"])
@login_required
@advisor_required
def admin_vehicle_concerns(car_id):
    car = Car.query.get_or_404(car_id)

    ownership = CarOwnership.query.filter_by(
        car_id=car.id,
        is_active=True,
    ).first()

    concerns = (
        CarFault.query.filter_by(car_id=car.id)
        .order_by(CarFault.created_at.desc())
        .all()
    )

    active_concerns = [c for c in concerns if c.status != "resolved"]

    return render_template(
        "admin/vehicle_concerns.html",
        car=car,
        ownership=ownership,
        concerns=concerns,
        active_concerns=active_concerns,
        disclaimer=CLINICAL_DISCLAIMER,
    )


# =====================================================
# ADMIN — REVIEW CONCERN
# =====================================================


@admin_bp.route("/concerns/<int:concern_id>/review", methods=["POST"])
@login_required
@advisor_required
def admin_review_concern(concern_id):
    concern = CarFault.query.get_or_404(concern_id)

    if concern.status == "reported":
        concern.status = "under_review"
        concern.reviewed_at = datetime.utcnow()
        concern.reviewed_by = current_user.id

        db.session.commit()

        flash("Concern is now under professional review.", "success")

    return redirect(request.referrer or url_for("admin.admin_reported_concerns"))


# ===================================
# ADMIN - MONITOR CONCERN
# ===================================


@admin_bp.route("/concerns/<int:concern_id>/monitor", methods=["POST"])
@login_required
@advisor_required
def admin_monitor_concern(concern_id):
    concern = CarFault.query.get_or_404(concern_id)

    if concern.status in ("reported", "under_review"):
        concern.status = "monitoring"
        db.session.commit()

        flash("Concern moved to monitoring.", "success")

    return redirect(request.referrer or url_for("admin.admin_reported_concerns"))


# =====================================================
# ADMIN — RESOLVE CONCERN
# =====================================================


@admin_bp.route("/concerns/<int:concern_id>/resolve", methods=["POST"])
@login_required
@advisor_required
def admin_resolve_concern(concern_id):
    concern = CarFault.query.get_or_404(concern_id)

    if concern.status != "resolved":
        concern.status = "resolved"
        concern.resolved_at = datetime.utcnow()
        concern.resolved_by = current_user.id
        db.session.commit()

        flash("Concern resolved.", "success")

    return redirect(request.referrer or url_for("admin.admin_reported_concerns"))


# =====================================================
# ADMIN — VEHICLE PROFILE VIEW
# =====================================================


@admin_bp.route("/cars/<int:car_id>", endpoint="view_vehicle")
@login_required
@advisor_required
def admin_view_vehicle(car_id):
    try:
        car = Car.query.get_or_404(car_id)
        whatsapp_link = request.args.get("whatsapp_link")

        ownership = CarOwnership.query.filter_by(
            car_id=car.id,
            is_active=True,
        ).first()

        active_driver = CarDriver.query.filter_by(
            car_id=car.id,
            is_active=True,
        ).first()

        if ownership:
            health = calculate_vehicle_health(car, ownership)
        else:
            health = {
                "health_status": "unknown",
                "label": "Assessment unavailable",
                "risk_reasons": ["Vehicle not under active care"],
                "next_action": "Assign to Ajebo Fix advisor",
            }

        try:
            if ownership:
                guidance = RinaCareGuidanceEngine.generate_guidance(
                    car.id, ownership.user_id
                )

                care_context = RinaCareContextService.get_active_care_context(
                    car.id, ownership.user_id
                )

                escalation = RinaEscalationEngine.evaluate(
                    health, guidance, care_context
                )
            else:
                guidance = None
                care_context = None
                escalation = None

        except Exception as e:
            print("🔥 INTELLIGENCE ERROR:", str(e))
            guidance = None
            care_context = None
            escalation = None

        consultations = Consultation.query.filter_by(car_id=car.id).all()
        assessments = VehicleAssessment.query.filter_by(car_id=car.id).all()

        conversation_records = (
            ConversationRecord.query.filter_by(vehicle_id=car.id)
            .order_by(ConversationRecord.created_at.desc())
            .limit(20)
            .all()
        )

        treatment_plans = (
            TreatmentPlan.query.filter_by(car_id=car.id)
            .order_by(TreatmentPlan.created_at.desc())
            .all()
        )

        historical_sources = historical_source_summaries(car.id, limit=5)
        historical_episode_views = historical_episode_status_views(
            car_id=car.id,
            source_summaries=historical_source_summaries(car.id),
            limit=3,
        )

        has_active_consultation = any(
            getattr(c, "status", None) == "in_progress" for c in consultations
        )

        return render_template(
            "car_detail.html",
            car=car,
            ownership=ownership,
            health=health,
            guidance=guidance,
            care_context=care_context,
            escalation=escalation,
            consultations=consultations,
            assessments=assessments,
            conversation_records=conversation_records,
            treatment_plans=treatment_plans,
            historical_sources=historical_sources,
            historical_episode_views=historical_episode_views,
            CARE_PLAN_LABELS=CARE_PLAN_LABELS,
            has_feature=has_feature,
            FEATURE_EMERGENCY_REVIEW=FEATURE_EMERGENCY_REVIEW,
            FEATURE_PRIORITY_SCHEDULING=FEATURE_PRIORITY_SCHEDULING,
            FEATURE_PREVENTIVE_TRACKING=FEATURE_PREVENTIVE_TRACKING,
            FEATURE_PRIORITY_COORDINATION=FEATURE_PRIORITY_COORDINATION,
            FEATURE_PROACTIVE_REMINDERS=FEATURE_PROACTIVE_REMINDERS,
            has_active_consultation=has_active_consultation,
            disclaimer=CLINICAL_DISCLAIMER,
            is_admin_view=True,
            active_driver=active_driver,
            whatsapp_link=whatsapp_link,
        )

    except Exception as e:
        print("🔥 VEHICLE PAGE ERROR:", str(e))
        return "Something broke. Check logs.", 500


# =====================================================
# ADMIN — ADD SERVICE (ON BEHALF OF CLIENT)
# =====================================================


@admin_bp.route("/cars/<int:car_id>/service/add", methods=["GET", "POST"])
@login_required
@advisor_required
def admin_add_service(car_id):
    car = Car.query.get_or_404(car_id)
    ownership = CarOwnership.query.filter_by(
        car_id=car.id,
        is_active=True,
    ).first_or_404()

    # AUTHORITY GATE
    try:
        require_active_consultation(car_id)
    except PermissionError as e:
        flash(str(e), "error")
        return redirect(url_for("admin.view_vehicle", car_id=car.id))

    if request.method == "POST":
        service_type = request.form.get("service_type", "").strip()
        mileage = request.form.get("mileage", type=int)
        description = request.form.get("description", "").strip()
        service_date = request.form.get("service_date")

        if not service_type or mileage is None or not service_date:
            flash("All required fields must be completed.", "error")
            return redirect(request.referrer)

        if mileage < (car.current_mileage or 0):
            flash("Mileage cannot be lower than current vehicle mileage.", "error")
            return redirect(request.referrer)

        fingerprint = hashlib.sha256(
            f"{car.id}|{ownership.id}|{service_type}|{mileage}|{service_date}|admin".encode()
        ).hexdigest()

        if VehicleEvent.query.filter_by(fingerprint=fingerprint).first():
            flash("Duplicate service record detected.", "error")
            return redirect(request.referrer)

        car.current_mileage = mileage

        event = VehicleEvent(
            car_id=car.id,
            ownership_id=ownership.id,
            event_type="service",
            title=service_type,
            description=description,
            mileage=mileage,
            source="admin",
            fingerprint=fingerprint,
            created_by=current_user.id,
            created_at=datetime.fromisoformat(service_date),
            is_deleted=False,
        )

        db.session.add(event)
        db.session.commit()

        flash("Service record added.", "success")
        return redirect(url_for("admin.admin_vehicle_records", car_id=car.id))

    return render_template(
        "admin/add_service.html",
        car=car,
        ownership=ownership,
        disclaimer=CLINICAL_DISCLAIMER,
    )


# =====================================================
# ADMIN — PDF EXPORT (CONFIDENTIAL)
# =====================================================


@admin_bp.route("/cars/<int:car_id>/records/pdf", methods=["GET"])
@login_required
@advisor_required
def admin_vehicle_records_pdf(car_id):
    ownership = CarOwnership.query.filter_by(
        car_id=car_id,
        is_active=True,
    ).first_or_404()

    # AUTHORITY GATE
    car = ownership.car
    services = VehicleEvent.query.filter_by(
        car_id=car.id,
        ownership_id=ownership.id,
        is_deleted=False,
    ).all()

    concerns = CarFault.query.filter_by(car_id=car.id).all()
    health = calculate_vehicle_health(car, ownership)

    return render_template(
        "reports/timeline.html",
        car=car,
        ownership=ownership,
        services=services,
        concerns=concerns,
        health=health,
        is_admin_view=True,
        is_pdf_export=True,
        print_mode=True,
        exported_by=current_user.email,
        exported_at=datetime.utcnow(),
        disclaimer=CLINICAL_DISCLAIMER,
    )


# =====================================================
# ADMIN — ADD CONCERN / OBSERVATION
# =====================================================


@admin_bp.route("/cars/<int:car_id>/concerns/add", methods=["GET", "POST"])
@login_required
@advisor_required
def admin_add_concern(car_id):
    # A new reported concern is an intake record, not a treatment or an
    # assessment. It must remain available after a consultation has closed.
    car = require_vehicle_access(
        car_id, allow_owner=False, allow_driver=False, allow_advisor=True
    )
    ownership = CarOwnership.query.filter_by(
        car_id=car.id, is_active=True,
    ).first()

    if request.method == "POST":
        observed_at_raw = (request.form.get("observed_at") or "").strip()
        try:
            observed_at = (
                datetime.fromisoformat(observed_at_raw)
                if observed_at_raw else None
            )
            concern, _created = record_advisor_reported_concern(
                car_id=car.id,
                actor_user_id=current_user.id,
                description=request.form.get("description", ""),
                category=request.form.get("category", "other"),
                observed_at=observed_at,
                source="admin",
            )
            db.session.commit()
        except (ValueError, ConcernCaptureError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return redirect(url_for("admin.admin_add_concern", car_id=car.id))
        flash(f"Reported Concern #{concern.id} recorded for professional review.", "success")
        return redirect(url_for("admin.admin_reported_concerns", car_id=car.id))

    return render_template(
        "admin/add_concern.html",
        car=car,
        ownership=ownership,
        disclaimer=CLINICAL_DISCLAIMER,
    )


# ======================================================
# ADMIN - VEHICLE MEDICAL FILE / CARE HISTORY
# ======================================================


@admin_bp.route("/cars/<int:car_id>/records", methods=["GET"])
@login_required
@advisor_required
def admin_vehicle_records(car_id):
    """
    ADMIN VIEW — Vehicle Medical File (Read-only)
    Full care timeline
    Services + reported concerns
    Health snapshot
    No mutations
    """

    # ---------------------------------------------------
    # Resolve ACTIVE ownership (authoritative)
    # -------------------------------------------------------
    ownership = CarOwnership.query.filter_by(
        car_id=car_id,
        is_active=True,
    ).first_or_404()

    car = ownership.car

    # ---------------------------------------
    # Service / treatment history
    # ---------------------------------------
    services = (
        VehicleEvent.query.filter_by(
            car_id=car.id,
            ownership_id=ownership.id,
            is_deleted=False,
        )
        .order_by(VehicleEvent.created_at.desc())
        .all()
    )

    # -----------------------------------------
    # Reported concerns (observational)
    # -----------------------------------------
    concerns = (
        CarFault.query.filter_by(car_id=car.id)
        .order_by(CarFault.created_at.desc())
        .all()
    )

    # -----------------------------------------
    # Health assessment
    # -----------------------------------------
    assessments = VehicleAssessment.query.filter_by(car_id=car.id).all()

    # ----------------------------------------------
    # Health snapshot (interpreted, non-diagnostic)
    # ------------------------------------------------
    health = calculate_vehicle_health(car, ownership, include_trace=True, include_history=True,
                                       trace_documents=reviewed_documents_visible(current_user))

    conversation_records = ConversationRecord.query.filter_by(vehicle_id=car.id).all()

    timeline = []

    for service in services:
        timeline.append(
            {
                "type": "service",
                "date": service.created_at,
                "title": service.title,
                "description": service.description,
                "status": "completed",
            }
        )

    for concern in concerns:
        timeline.append(
            {
                "type": "concern",
                "date": concern.created_at,
                "title": concern.title,
                "description": concern.description,
                "status": concern.status,
            }
        )

    for consultation in Consultation.query.filter_by(car_id=car.id).all():

        timeline.append(
            {
                "type": "consultation",
                "date": consultation.created_at,
                "title": "Consultation",
                "description": consultation.summary
                or consultation.client_visible_summary
                or "Professional consultation reported.",
                "status": consultation.status,
            }
        )

    for assessment in assessments:

        timeline.append(
            {
                "type": "assessment",
                "date": assessment.finalized_at or assessment.created_at,
                "title": "Vehicle Assessment",
                "description": assessment.professional_recommendation
                or "Assessment finalized.",
                "status": assessment.status,
            }
        )

    for record in conversation_records:

        timeline.append(
            {
                "type": "conversation",
                "date": record.created_at,
                "title": record.concern,
                "description": record.advisor_summary,
                "status": record.urgency_level,
            }
        )

    timeline.sort(key=lambda x: x["date"] or datetime.utcnow(), reverse=True)

    # ------------------------------------------------
    # Render shared Medical File UI
    # -------------------------------------------------
    return render_template(
        "reports/timeline.html",
        car=car,
        ownership=ownership,
        services=services,
        concerns=concerns,
        health=health,
        timeline=timeline,
        disclaimer=CLINICAL_DISCLAIMER,
        is_admin_view=True,  # 🔑 important
    )


# ===========================================
# ADMIN SCHEDULE CONSULTATION
# ===========================================


@admin_bp.route("/cars/<int:car_id>/consultations/schedule", methods=["GET", "POST"])
@login_required
@advisor_required
def admin_schedule_consultation(car_id):
    car = Car.query.get_or_404(car_id)

    ownership = CarOwnership.query.filter_by(
        car_id=car.id,
        is_active=True,
    ).first_or_404()

    if request.method == "POST":
        scheduled_for_raw = request.form.get("scheduled_for")
        if not scheduled_for_raw:
            flash("Scheduled date is required.", "error")
            return redirect(request.referrer)

        consultation = Consultation(
            car_id=car.id,
            ownership_id=ownership.id,
            advisor_id=current_user.id,
            client_id=ownership.user_id,
            scheduled_for=datetime.fromisoformat(scheduled_for_raw),
            status="scheduled",
        )

        db.session.add(consultation)
        db.session.commit()

        flash("Consultation scheduled.", "success")
        return redirect(url_for("admin.admin_consultations"))

    return render_template(
        "admin/schedule_consultation.html",
        car=car,
        ownership=ownership,
    )


# ===========================================
# BEGIN CONSULTATION (authority unlock)
# ===========================================


@admin_bp.route("/consultations/<int:consultation_id>/start", methods=["POST"])
@login_required
@advisor_required
def admin_start_consultation(consultation_id):
    """
    Begin a scheduled consultation.
    This route ONLY transitions the consultation to 'in_progress'.
    It intentionally does NOT create a VehicleAssessment.
    """

    consultation = Consultation.query.get_or_404(consultation_id)

    # ------------------------------------------------
    # Guard: Only scheduled consultations can start
    # ------------------------------------------------
    if consultation.status != "scheduled":
        flash("Consultation cannot be started.", "error")
        return redirect(url_for("admin.admin_consultations"))

    # ------------------------------------------------
    # Transition state
    # ------------------------------------------------
    consultation.status = "in_progress"
    consultation.started_at = datetime.utcnow()

    # ------------------------------------------------
    # Persist safely
    # ------------------------------------------------
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash("Failed to start consultation due to a system error.", "error")
        return redirect(url_for("admin.admin_consultations"))

    flash("Consultation is now in progress.", "success")
    return redirect(url_for("admin.admin_consultations"))


# ============================================
# COMPLETE CONSULTATION
# ============================================


@admin_bp.route(
    "/consultations/<int:consultation_id>/complete", methods=["GET", "POST"]
)
@login_required
@advisor_required
def admin_complete_consultation(consultation_id):
    """
    Complete a consultation.
    Requires:
      - consultation.status == "in_progress"
      - a VehicleAssessment exists for this consultation and is finalized
    If request.method == GET -> render the completion form.
    If POST -> persist summary + complete consultation.
    """
    consultation = Consultation.query.get_or_404(consultation_id)

    if consultation.status != "in_progress":
        flash("Only active consultations can be completed.", "error")
        return redirect(url_for("admin.admin_consultations"))

    # Find the assessment (there should be at most one because of unique constraint)
    assessment = VehicleAssessment.query.filter_by(
        consultation_id=consultation.id
    ).first()

    # If GET: render form (same behavior as you had before)
    if request.method == "GET":
        return render_template(
            "admin/complete_consultation.html",
            consultation=consultation,
            assessment=assessment,
        )

    # POST: validate assessment finalized state
    # Use both status and is_finalized for safety
    if not assessment:
        flash(
            "Cannot complete consultation: no assessment exists. Start and finalize an assessment first.",
            "error",
        )
        return redirect(url_for("admin.admin_consultations"))

    if not (
        assessment.is_finalized
        or (assessment.status and assessment.status == "finalized")
    ):
        flash(
            "Cannot complete consultation: the assessment must be finalized first.",
            "error",
        )
        return redirect(url_for("admin.admin_consultations"))

    # Persist completion data
    consultation.status = "completed"
    consultation.completed_at = datetime.utcnow()
    consultation.summary = (
        request.form.get("summary", "").strip() or consultation.summary
    )
    consultation.client_visible_summary = (
        request.form.get("client_visible_summary", "").strip()
        or consultation.client_visible_summary
    )

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        flash("Failed to complete consultation (database error).", "error")
        return redirect(url_for("admin.admin_consultations"))

    flash("Consultation completed.", "success")
    return redirect(url_for("admin.view_vehicle", car_id=consultation.car_id))


# ===========================================
# ADMIN — CONSULTATION QUEUE (AUTHORITY GATE)
# ===========================================


@admin_bp.route("/consultations", methods=["GET"])
@login_required
@advisor_required
def admin_consultations():
    """
    Advisor consultation queue.

    Shows all consultations grouped by status:
    - scheduled
    - in_progress
    - completed

    This is the authority gate for all vehicle care actions.
    """

    # --------------------------------------------------
    # Fetch consultations (latest first)
    # --------------------------------------------------
    consultations = Consultation.query.order_by(Consultation.scheduled_for.asc()).all()

    # --------------------------------------------------
    # Canonical grouping (DO NOT change keys)
    # --------------------------------------------------
    grouped = {
        "scheduled": [],
        "in_progress": [],
        "completed": [],
    }

    # --------------------------------------------------
    # Defensive grouping (protects against bad data)
    # --------------------------------------------------
    for c in consultations:
        if c.status in grouped:
            grouped[c.status].append(c)
        else:
            # Unknown status → quarantine safely
            grouped["scheduled"].append(c)

    # --------------------------------------------------
    # Render advisor console
    # --------------------------------------------------
    return render_template(
        "admin/consultations.html",
        grouped=grouped,
        disclaimer=CLINICAL_DISCLAIMER,
        now=datetime.utcnow(),
    )


# ==========================================
# ADMIN - START ASSESSMENT ROUTE
# ==========================================


@admin_bp.route(
    "/consultations/<int:consultation_id>/assessment/start", methods=["POST"]
)
@login_required
@advisor_required
def admin_start_assessment(consultation_id):

    consultation = Consultation.query.get_or_404(consultation_id)

    if consultation.status != "in_progress":
        flash("Consultation must be active first.", "error")
        return redirect(url_for("admin.admin_consultations"))

    assessment = VehicleAssessment.query.filter_by(
        consultation_id=consultation.id
    ).first()

    # ----------------------------------
    # If assessment exists
    # ----------------------------------
    if assessment:

        if assessment.status == "draft":
            flash("Continuing draft assessment.", "info")
            return redirect(
                url_for("admin.admin_edit_assessment", assessment_id=assessment.id)
            )

        if assessment.status == "finalized":
            flash("Assessment already finalized.", "info")
            return redirect(url_for("admin.view_vehicle", car_id=consultation.car_id))

    # ----------------------------------
    # Create new draft assessment
    # ----------------------------------

    assessment = VehicleAssessment(
        consultation_id=consultation.id,
        car_id=consultation.car_id,
        advisor_id=current_user.id,
        vin=consultation.car.vin,
        mileage_at_assessment=consultation.car.current_mileage,
        engine_number=consultation.car.engine_number,
        engine_type=consultation.car.engine_type,
        status="draft",
    )

    db.session.add(assessment)
    db.session.commit()

    flash("Assessment started.", "success")

    return redirect(url_for("admin.admin_edit_assessment", assessment_id=assessment.id))


# ============================================
# ASSESSMENT EDIT ROUTE (DRAFT ONLY)
# ============================================
@admin_bp.route("/assessments/<int:assessment_id>/edit", methods=["GET", "POST"])
@login_required
@advisor_required
def admin_edit_assessment(assessment_id):

    assessment = VehicleAssessment.query.get_or_404(assessment_id)

    if assessment.status != "draft":
        abort(403)

    if request.method == "POST":

        # -----------------------------------------------
        # SAVE RISKS
        # -----------------------------------------------
        VehicleAssessmentRisk.query.filter_by(assessment_id=assessment.id).delete()

        descriptions = request.form.getlist("risk_description")
        causes = request.form.getlist("risk_cause")
        consequences = request.form.getlist("risk_consequence")
        urgencies = request.form.getlist("risk_urgency")

        for description, cause, consequence, urgency in zip(
            descriptions, causes, consequences, urgencies
        ):

            if description:

                risk = VehicleAssessmentRisk(
                    assessment_id=assessment.id,
                    description=description,
                    likely_cause=cause,
                    consequence_if_ignored=consequence,
                    urgency=urgency,
                )

                db.session.add(risk)

        # -------------------------------
        # SYSTEM STATUS (for risk engine)
        # -------------------------------
        assessment.engine_status = request.form.get("engine_status")
        assessment.transmission_status = request.form.get("transmission_status")
        assessment.suspension_status = request.form.get("suspension_status")
        assessment.electrical_status = request.form.get("electrical_status")
        assessment.cooling_status = request.form.get("cooling_status")

        # -------------------------------
        # COST VS CONSEQUENCE
        # -------------------------------

        assessment.cost_consequence_analysis = request.form.get(
            "cost_vs_consequence_analysis"
        )

        # -------------------------------
        # TREATMENT OPTIONS (supports A/B/C)
        # -------------------------------

        VehicleAssessmentTreatmentOption.query.filter_by(
            assessment_id=assessment.id
        ).delete()

        titles = request.form.getlist("treatment_title")
        descriptions = request.form.getlist("treatment_description")
        codes = request.form.getlist("treatment_code")

        for i in range(len(titles)):

            if titles[i] and descriptions[i]:

                option = VehicleAssessmentTreatmentOption(
                    assessment_id=assessment.id,
                    option_code=codes[i],
                    title=titles[i],
                    description=descriptions[i],
                )

                db.session.add(option)

        # -------------------------------
        # PROFESSIONAL RECOMMENDATION
        # -------------------------------
        assessment.professional_recommendation = request.form.get(
            "professional_recommendation"
        )

        db.session.commit()

        flash("Assessment saved.", "success")

    # -------------------------------
    # Calculate risk after loading
    # -------------------------------
    risk = calculate_assessment_risk(assessment)

    return render_template(
        "admin/edit_assessment.html",
        assessment=assessment,
        risk=risk,
    )


# =============================================
# FINALIZE ASSESSMENT ROUTE (POINT OF NO RETURN)
# =============================================


@admin_bp.route("/assessments/<int:assessment_id>/finalize", methods=["POST"])
@login_required
@advisor_required
def admin_finalize_assessment(assessment_id):
    assessment = VehicleAssessment.query.get_or_404(assessment_id)

    if not assessment.engine_status:
        flash("Engine status is required before finalizing.", "error")
        return redirect(url_for("admin.admin_consultations"))

    if assessment.status != "draft":
        abort(403)

    if not all(
        [
            assessment.engine_status,
            assessment.transmission_status,
            assessment.suspension_status,
            assessment.electrical_status,
            assessment.cooling_status,
        ]
    ):
        flash("All system statuses are required before finalizing.", "error")
        return redirect(url_for("admin.admin_consultations"))

    assessment.status = "finalized"
    assessment.is_finalized = True
    assessment.finalized_at = datetime.utcnow()
    assessment.finalized_by = current_user.id

    plan = TreatmentPlan(
        car_id=assessment.car_id,
        consultation_id=assessment.consultation_id,
        assessment_id=assessment.id,
        advisor_id=current_user.id,
        title="Vehicle Treatment Plan",
        internal_instructions=assessment.professional_recommendation,
        client_summary=(
            "A professional treatment pathway " "has been created for this vehicle."
        ),
        status="approved",
    )

    db.session.add(plan)

    db.session.commit()

    flash("Assessment finalized. This document is now locked.", "success")
    return redirect(url_for("admin.view_vehicle", car_id=assessment.car_id))


# ===========================================
# ADVISOR CONTROL PANEL ROUTE
# ===========================================
@admin_bp.route("/control", methods=["GET"])
@login_required
@advisor_required
def advisor_control_panel():

    today = datetime.utcnow().date()

    # consultations today
    consultations_today = Consultation.query.filter(
        func.date(Consultation.scheduled_for) == today
    ).all()

    # active consultations
    active_consultations = Consultation.query.filter_by(status="in_progress").all()

    # draft assessments
    draft_assessments = (
        VehicleAssessment.query.filter_by(status="draft")
        .order_by(VehicleAssessment.created_at.asc())
        .limit(10)
        .all()
    )

    # vehicles needing attention
    cars = Car.query.join(CarOwnership).filter(CarOwnership.is_active == (True)).all()

    vehicles_at_risk = []

    for car in cars:

        ownership = CarOwnership.query.filter_by(car_id=car.id, is_active=True).first()

        if not ownership:
            continue

        health = calculate_vehicle_health(car, ownership)

        if health["health_status"] in ("critical", "attention"):
            vehicles_at_risk.append({"car": car, "health": health})

    return render_template(
        "admin/control_panel.html",
        consultations_today=consultations_today,
        active_consultations=active_consultations,
        draft_assessments=draft_assessments,
        vehicles_at_risk=vehicles_at_risk,
    )


# ========================================================
# ADMIN GENERATE DRIVER INVITE HELPER FUNCTION
# ========================================================


def generate_driver_code(car_id, owner_id):
    code = str(uuid.uuid4())[:8].upper()

    access = AccessCode(
        code=code,
        role="driver",
        car_id=car_id,
        owner_id=owner_id,
        expires_at=datetime.utcnow() + timedelta(hours=24),
    )

    db.session.add(access)
    db.session.commit()

    return code


# ===========================================================
# ADMIN INVITE DRIVER ROUTE
# ===========================================================


@admin_bp.route("/cars/<int:car_id>/invite-driver", methods=["POST"])
@login_required
@advisor_required
def invite_driver(car_id):

    car = Car.query.get_or_404(car_id)

    ownership = CarOwnership.query.filter_by(
        car_id=car_id, is_active=True
    ).first_or_404()

    code = str(uuid.uuid4())[:8].upper()

    invite = AccessCode(
        code=code,
        role="driver",
        car_id=car_id,
        owner_id=ownership.user_id,
        expires_at=datetime.utcnow() + timedelta(hours=24),
    )

    db.session.add(invite)
    db.session.commit()

    # WhatsApp share link
    whatsapp_link = (
        f"https://wa.me/?text="
        f"You've been invited to manage a vehicle on Aura by Ajebo Fix.%0A"
        f"Use Access Code: {code}%0A"
        f"https://ajebo-fix-aura-production.up.railway.app/auth/login%0A "
        f"This code expires in 24 hours."
    )

    flash(f"Invite code: {code}", "success")
    flash("Driver invite created. Share via WhatsApp below.", "info")

    return redirect(
        url_for("admin.view_vehicle", car_id=car_id, whatsapp_link=whatsapp_link)
    )


# ==================================================
# ADMIN REMOVE DRIVER ROUTE
# ==================================================


@admin_bp.route("/drivers/remove/<int:driver_id>", methods=["POST"])
@login_required
@advisor_required
def remove_driver(driver_id):

    assignment = CarDriver.query.get_or_404(driver_id)

    assignment.is_active = False

    db.session.commit()

    flash("Driver removed successfully.", "success")

    return redirect(request.referrer)


# ==================================================
# ADMIN START TREATMENT PLAN ROUTE
# ==================================================
@admin_bp.route("/treatment-plans/<int:plan_id>/start", methods=["POST"])
@login_required
@advisor_required
def start_treatment_plan(plan_id):

    plan = TreatmentPlan.query.get_or_404(plan_id)

    plan.status = "in_progress"

    db.session.commit()

    flash("Treatment plan started.", "success")

    return redirect(request.referrer)


# ==================================================
# ADMIN COMPLETE TREATMENT PLAN ROUTE
# ==================================================
@admin_bp.route("/treatment-plans/<int:plan_id>/complete", methods=["POST"])
@login_required
@advisor_required
def complete_treatment_plan(plan_id):

    plan = TreatmentPlan.query.get_or_404(plan_id)

    plan.status = "completed"

    db.session.commit()

    flash("Treatment plan completed.", "success")

    return redirect(request.referrer)


# ==================================================
# ADMIN DEFER TREATMENT PLAN ROUTE
# ==================================================
@admin_bp.route("/treatment-plans/<int:plan_id>/defer", methods=["POST"])
@login_required
@advisor_required
def defer_treatment_plan(plan_id):

    plan = TreatmentPlan.query.get_or_404(plan_id)

    plan.status = "deferred"

    db.session.commit()

    flash("Treatment plan moved to monitoring.", "success")

    return redirect(request.referrer)


# =================================
# ADMIN TOGGLE PRIORITY ACCESS
# =================================
@admin_bp.route("/cars/<int:car_id>/priority-access", methods=["POST"])
@login_required
@advisor_required
def toggle_priority_access(car_id):

    ownership = CarOwnership.query.filter_by(
        car_id=car_id,
        is_active=True,
    ).first_or_404()

    ownership.priority_access = not ownership.priority_access

    db.session.commit()

    flash("Priority access updated.", "success")

    return redirect(request.referrer)


# =================================
# ADMIN UPDATE CARE PATHWAY
# ================================
@admin_bp.route("/cars/<int:car_id>/care-pathway", methods=["POST"])
@login_required
@advisor_required
def update_care_pathway(car_id):

    ownership = CarOwnership.query.filter_by(
        car_id=car_id,
        is_active=True,
    ).first_or_404()

    care_plan = request.form.get("care_plan")

    allowed = [
        "active_monitoring",
        "preventive_coverage",
        "priority_access",
    ]

    if care_plan not in allowed:
        flash("Invalid care pathway.", "error")
        return redirect(request.referrer)

    ownership.care_plan = request.form.get("care_plan")

    # TEMPORARY migration sync
    ownership.priority_access = care_plan == "priority_access"

    db.session.commit()

    flash("Care pathway updated.", "success")

    return redirect(request.referrer)


# =====================================================
# ADMIN GLOBAL SEARCH
# =====================================================


@admin_bp.route("/search", methods=["GET"])
@login_required
@advisor_required
def admin_global_search():

    query = request.args.get("q", "").strip()

    results = []

    if query:

        ownerships = (
            db.session.query(CarOwnership)
            .join(Car)
            .join(User)
            .filter(
                or_(
                    Car.brand.ilike(f"%{query}%"),
                    Car.model.ilike(f"%{query}%"),
                    Car.vin.ilike(f"%{query}%"),
                    CarOwnership.plate_number.ilike(f"%{query}%"),
                    User.name.ilike(f"%{query}%"),
                    User.email.ilike(f"%{query}%"),
                    User.phone_number.ilike(f"%{query}%"),
                )
            )
            .filter(CarOwnership.is_active.is_(True))
            .all()
        )

        for ownership in ownerships:

            car = ownership.car
            user = ownership.user

            active_concerns = CarFault.query.filter(
                CarFault.car_id == car.id,
                CarFault.status != "resolved",
            ).count()

            active_consultation = Consultation.query.filter(
                Consultation.car_id == car.id,
                Consultation.status == "in_progress",
            ).first()

            results.append(
                {
                    "car": car,
                    "owner": user,
                    "ownership": ownership,
                    "active_concerns": active_concerns,
                    "active_consultation": active_consultation,
                }
            )

    return render_template(
        "admin/search_results.html",
        query=query,
        results=results,
    )


# =====================================================
# ALERT CENTER
# =====================================================


@admin_bp.route("/alerts")
@login_required
@advisor_required
def admin_alert_center():
    queue = request.args.get("view", "active")
    if queue not in {"active", "resolved"}:
        abort(400)
    pagination = None
    if queue == "resolved":
        page = request.args.get("page", 1, type=int)
        alerts, pagination = AlertHistoryService.resolved_page(page=max(1, page))
    else:
        alerts = AlertService.build_alert_center()

    return render_template(
        "admin/alerts.html",
        alerts=alerts,
        queue=queue,
        pagination=pagination,
        alert_history_styles=True,
    )


@admin_bp.get("/alerts/<int:alert_id>/history")
@login_required
@advisor_required
def alert_history(alert_id):
    signal = db.session.get(VehicleHealthAlert, alert_id)
    if signal is None:
        abort(404)
    require_vehicle_access(signal.car_id, allow_owner=False, allow_advisor=True)
    return render_template(
        "admin/alert_history.html",
        **AlertHistoryService.detail(signal),
        alert_history_styles=True,
    )


# ===================================================
# ADMIN ACKNOWLEDGE ALERT
# ===================================================
@admin_bp.route("/alerts/<int:alert_id>/acknowledge", methods=["POST"])
@advisor_required
def acknowledge_alert(alert_id):

    alert = VehicleHealthAlert.query.get_or_404(alert_id)

    alert.status = "acknowledged"
    alert.acknowledged_at = datetime.utcnow()
    alert.acknowledged_by_id = current_user.id

    db.session.commit()

    flash("Alert acknowledged", "success")

    return redirect(url_for("admin.admin_alert_center"))


# ===================================================
# ADMIN RESOLVE ALERT
# ===================================================
@admin_bp.route("/alerts/<int:alert_id>/resolve", methods=["POST"])
@advisor_required
def resolve_alert(alert_id):

    alert = VehicleHealthAlert.query.get_or_404(alert_id)

    alert.status = "resolved"
    alert.is_active = False
    alert.resolved_at = datetime.utcnow()

    db.session.commit()

    flash("Alert resolved", "success")

    return redirect(url_for("admin.admin_alert_center"))


# =====================================================
# ADVISOR NOTES
# =====================================================


@admin_bp.route(
    "/clients/<int:user_id>/notes/add",
    methods=["POST"],
)
@login_required
@advisor_required
def add_advisor_note(user_id):

    user = User.query.get_or_404(user_id)

    note_text = request.form.get("note", "").strip()

    if not note_text:

        flash(
            "Note cannot be empty.",
            "error",
        )

        return redirect(request.referrer)

    note = AdvisorNote(
        user_id=user.id,
        advisor_id=current_user.id,
        note=note_text,
    )

    db.session.add(note)
    db.session.commit()

    flash(
        "Advisor note saved.",
        "success",
    )

    return redirect(request.referrer)


# =====================================================
# ADMIN CLIENT PROFILE
# =====================================================
@admin_bp.route("/clients/<int:user_id>")
@login_required
@advisor_required
def admin_client_profile(user_id):

    user = User.query.get_or_404(user_id)

    ownerships = CarOwnership.query.filter_by(
        user_id=user.id,
        is_active=True,
    ).all()

    notes = (
        AdvisorNote.query.filter_by(user_id=user.id)
        .order_by(AdvisorNote.created_at.desc())
        .all()
    )

    return render_template(
        "admin/client_profile.html",
        client=user,
        ownerships=ownerships,
        notes=notes,
        account_status=ClientOnboardingService.account_status(user),
        latest_invitation=ClientOnboardingService.latest_invitation(user.id),
        can_reissue_invitation=ClientOnboardingService.can_reissue_invitation(user),
    )


# =====================================================
# ADMIN DECODE VEHICLE VIN
# =====================================================
@admin_bp.post("/vehicles/<int:car_id>/decode-vin")
@login_required
@advisor_required
def decode_vehicle_vin(car_id):
    """
    Decode a vehicle VIN and update VehicleProfile.
    """

    car = Car.query.get_or_404(car_id)

    service = VINDecoderService()

    result = service.update_vehicle_profile(car)

    if result.success:
        flash(
            "Vehicle VIN decoded successfully.",
            "success",
        )
    else:
        flash(
            result.errors[0] if result.errors else "VIN decoding failed.",
            "danger",
        )

    return redirect(
        url_for(
            "admin.view_vehicle",
            car_id=car.id,
        )
    )


# =====================================================
# ADMIN ADD VEHICLE DTC
# =====================================================


@admin_bp.post("/vehicles/<int:car_id>/dtcs/add")
@login_required
@advisor_required
def add_vehicle_dtc(car_id):
    """
    Resolve and store a vehicle Diagnostic Trouble Code.
    """

    car = Car.query.get_or_404(car_id)

    code = request.form.get(
        "code",
        "",
    ).strip()

    advisor_note = (
        request.form.get(
            "advisor_note",
            "",
        ).strip()
        or None
    )

    service = DTCDecoderService()

    result = service.add_vehicle_dtc(
        car=car,
        code=code,
        source="advisor",
        advisor_note=advisor_note,
    )

    if result.success:
        data = result.data or {}

        normalized_code = data.get(
            "code",
            code.upper(),
        )

        description = data.get(
            "description",
            "Definition recorded.",
        )

        if data.get("already_active"):
            flash(
                (f"DTC {normalized_code} is already active " "for this vehicle."),
                "info",
            )
        else:
            flash(
                (f"DTC {normalized_code} added successfully " f"({description})."),
                "success",
            )

    else:
        flash(
            (result.errors[0] if result.errors else "Unable to resolve DTC."),
            "danger",
        )

    return redirect(
        url_for(
            "admin.view_vehicle",
            car_id=car.id,
        )
    )


# =====================================================
# ADMIN CLEAR VEHICLE DTC
# =====================================================


@admin_bp.post("/vehicles/<int:car_id>/dtcs/<int:dtc_id>/clear")
@login_required
@advisor_required
def clear_vehicle_dtc(car_id, dtc_id):
    """
    Mark a DTC occurrence as cleared while preserving history.
    """

    car = Car.query.get_or_404(car_id)

    dtc = VehicleDTC.query.filter_by(
        id=dtc_id,
        car_id=car.id,
    ).first_or_404()

    if dtc.status == "cleared":
        flash(
            f"{dtc.code} has already been cleared.",
            "info",
        )

        return redirect(
            url_for(
                "admin.view_vehicle",
                car_id=car.id,
            )
        )

    service = DTCDecoderService()

    cleared = service.clear_vehicle_dtc(
        car=car,
        dtc_id=dtc.id,
        cleared_by_user_id=current_user.id,
    )

    if cleared:
        flash(
            f"{dtc.code} marked as cleared.",
            "success",
        )
    else:
        flash(
            f"Unable to clear {dtc.code}.",
            "danger",
        )

    return redirect(
        url_for(
            "admin.view_vehicle",
            car_id=car.id,
        )
    )


# ===================================================
# ADMIN CREDENTIAL RECOVERY (DRIVER / USER)
# ===================================================

# @admin_bp.route("/admin/reset-driver-password/<id>", methods=["GET", "POST"])
# @login_required
# @advisor_required
# def reset_driver_password(id):
