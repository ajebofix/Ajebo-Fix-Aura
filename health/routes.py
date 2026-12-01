from flask import Blueprint, jsonify
from flask_login import login_required, current_user

from models import VehicleHealthSnapshot, CarOwnership
from security.access import resolve_vehicle_authority

# =====================================================
# HEALTH RECORDS
# Aura — Private Automotive Health Portal
# =====================================================

health_bp = Blueprint("health_records", __name__)


# =====================================================
# SAFE ADVISOR CHECK
# =====================================================


def is_advisor(user):
    return hasattr(user, "is_admin") and user.is_admin()


# =====================================================
# CLIENT — HEALTH RECORD HISTORY (OWN VEHICLE)
# =====================================================


@health_bp.route("/cars/<int:car_id>/health/records", methods=["GET"])
@login_required
def client_vehicle_health_records(car_id):
    """
    Returns historical health records for a vehicle.
    Informational context only — not diagnostic.
    """

    # Ensure active stewardship
    ownership = CarOwnership.query.filter_by(
        car_id=car_id,
        user_id=current_user.id,
        is_active=True,
    ).first_or_404()

    records = (
        VehicleHealthSnapshot.query.filter_by(
            car_id=car_id,
            ownership_id=ownership.id,
        )
        .order_by(VehicleHealthSnapshot.created_at.asc())
        .all()
    )

    return (
        jsonify(
            {
                "vehicle_id": car_id,
                "stewardship_id": ownership.id,
                "record_count": len(records),
                "records": [
                    {
                        "health_status_index": r.health_score,
                        "health_status": r.health_status,
                        "observations": r.reasons,
                        "record_source": r.triggered_by,
                        "recorded_at": r.created_at.isoformat(),
                    }
                    for r in records
                ],
                "disclaimer": (
                    "Health records provide contextual insight and do not "
                    "constitute a mechanical diagnosis."
                ),
            }
        ),
        200,
    )


# =====================================================
# ADVISOR — HEALTH RECORD HISTORY (ANY VEHICLE)
# =====================================================


@health_bp.route("/advisor/cars/<int:car_id>/health/records", methods=["GET"])
@login_required
def advisor_vehicle_health_records(car_id):
    """
    Advisor-level access to full vehicle health record history.
    """

    if resolve_vehicle_authority(current_user.id, car_id) not in {"advisor", "administrator"}:
        return jsonify({"error": "Advisor access required"}), 403

    records = (
        VehicleHealthSnapshot.query.filter_by(car_id=car_id)
        .order_by(VehicleHealthSnapshot.created_at.asc())
        .all()
    )

    return (
        jsonify(
            {
                "vehicle_id": car_id,
                "record_count": len(records),
                "records": [
                    {
                        "stewardship_id": r.ownership_id,
                        "snapshot_id": r.id,
                        "reviewed_by_user_id": r.reviewed_by_user_id,
                        "review_due_at": r.review_due_at.isoformat() if r.review_due_at else None,
                        "review_reason": r.review_reason,
                        "evidence_context": r.evidence_context,
                        "health_status_index": r.health_score,
                        "health_status": r.health_status,
                        "observations": r.reasons,
                        "record_source": r.triggered_by,
                        "recorded_at": r.created_at.isoformat(),
                    }
                    for r in records
                ],
            }
        ),
        200,
    )


@health_bp.route("/advisor/cars/<int:car_id>/evidence-conflicts", methods=["GET", "POST"])
@login_required
def evidence_conflicts_workspace(car_id):
    from flask import abort, flash, redirect, render_template, request, url_for
    from extensions import db
    from models import Car
    from services.evidence_conflicts import ConflictError, conflict_projection, record_decision

    if resolve_vehicle_authority(current_user.id, car_id) not in {"advisor", "administrator"}:
        abort(403)
    car = Car.query.get_or_404(car_id)
    ownership = CarOwnership.query.filter_by(car_id=car_id, is_active=True).first_or_404()
    if request.method == "POST":
        try:
            evidence_id = request.form.get("evidence_id", type=int)
            if request.form.get("evidence_id") and evidence_id is None:
                raise ConflictError("Invalid supporting evidence reference.")
            version = request.form.get("version", type=int)
            if version is None:
                raise ConflictError("Missing review version.")
            record_decision(car_id=car_id, actor_user_id=current_user.id,
                case_key=request.form.get("case_key"), expected_version=version,
                state=request.form.get("state"), rationale=request.form.get("rationale"),
                verification_required=request.form.get("verification_required"),
                resolution_kind=request.form.get("resolution_kind"), evidence_id=evidence_id,
                source_a=request.form.get("source_a"), source_b=request.form.get("source_b"),
                resolution_source_key=request.form.get("resolution_source_key"),
                evidence_relevance=request.form.get("evidence_relevance"))
            db.session.commit()
            flash("Reconciliation decision recorded. Source findings remain unchanged.", "success")
        except (ConflictError, PermissionError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
        return redirect(url_for("health_records.evidence_conflicts_workspace", car_id=car_id))
    cases, history, sources = conflict_projection(car, ownership)
    return render_template("health/evidence_conflicts.html", car=car, cases=cases,
                           history=history, sources=sources)


@health_bp.route("/advisor/cars/<int:car_id>/observation", methods=["GET", "POST"])
@login_required
def observation_workspace(car_id):
    from flask import abort, flash, redirect, render_template, request, url_for
    from extensions import db
    from models import Car
    from services.observation_protocol import ObservationError, protocol_projection, record_observation
    from services.vehicle_intelligence import calculate_vehicle_health

    if resolve_vehicle_authority(current_user.id, car_id) not in {"advisor", "administrator"}:
        abort(403)
    car = Car.query.get_or_404(car_id)
    ownership = CarOwnership.query.filter_by(car_id=car.id, is_active=True).first_or_404()
    if request.method == "POST":
        try:
            record_observation(car_id=car.id, concern_id=request.form.get("concern_id", type=int),
                               actor_user_id=current_user.id, expected_version=request.form.get("version", type=int),
                               state=request.form.get("state"), fields=request.form)
            db.session.commit()
            flash("Observation decision recorded. Concern and overall health approvals remain separate.", "success")
        except (ObservationError, PermissionError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
        return redirect(url_for("health_records.observation_workspace", car_id=car.id))
    items, history, concerns = protocol_projection(car, ownership)
    return render_template("health/observation.html", car=car, items={p["concern_id"]: p for p in items},
                           history=history, concerns=concerns, health=calculate_vehicle_health(car, ownership))


@health_bp.get("/cars/<int:car_id>/assessment-evidence/history")
@login_required
def assessment_trace_history(car_id):
    from flask import abort, render_template
    from models import Car
    from services.assessment_trace import historical_projections

    authority = resolve_vehicle_authority(current_user.id, car_id)
    if authority not in {"owner", "advisor", "administrator"}:
        abort(404)
    car = Car.query.get_or_404(car_id)
    query = CarOwnership.query.filter_by(car_id=car_id, is_active=True)
    if authority == "owner":
        query = query.filter_by(user_id=current_user.id)
    ownership = query.first_or_404()
    return render_template("health/assessment_trace_history.html", car=car,
                           records=historical_projections(car, ownership), advisor_view=authority != "owner")
