import re
import hashlib
from sqlalchemy.orm import load_only

from flask import (
    Blueprint,
    abort,
    Response,
    flash,
    redirect,
    url_for,
    render_template,
    request,
)
from flask_login import login_required, current_user

from models import CarOwnership, VehicleAssessment
from models_professional_assessment import AssessmentReportSnapshot, AssessmentReportAccess, AssessmentReportVersion
from extensions import db
from services.assessment_report_builder import build_assessment_report
from services.assessment_report_pdf import build_assessment_pdf

assessments_bp = Blueprint(
    "admin_assessments",
    __name__,
    url_prefix="/admin/assessments",
)


# =====================================================
# SHARED — FINALIZED ASSESSMENT REPORT AUTHORITY
# =====================================================


def _authorized_finalized_assessment(assessment_id):
    assessment = VehicleAssessment.query.get_or_404(assessment_id)
    is_advisor = current_user.role == "admin"

    if not is_advisor:
        ownership = CarOwnership.query.filter_by(
            car_id=assessment.car_id,
            user_id=current_user.id,
            is_active=True,
        ).first()

        snapshot = AssessmentReportSnapshot.query.filter_by(assessment_id=assessment.id).first()
        if not ownership or (snapshot and ownership.id != assessment.consultation.ownership_id):
            flash("Access denied.", "error")
            return None, redirect(url_for("dashboard.aura_home"))

    if not assessment.is_finalized:
        if is_advisor:
            flash("Assessment must be finalized before the report is available.", "error")
            return None, redirect(
                request.referrer or url_for("admin.admin_dashboard")
            )

        flash("Assessment is not yet available.", "error")
        return None, redirect(url_for("cars.car_detail", car_id=assessment.car_id))

    return assessment, None


# =====================================================
# SHARED — CANONICAL FINALIZED ASSESSMENT REPORT
# =====================================================


@login_required
def assessment_report(assessment_id):
    """Serve one finalized HTML report under advisor/active-owner authority."""

    assessment, denied_response = _authorized_finalized_assessment(assessment_id)
    if denied_response is not None:
        return denied_response

    report = build_assessment_report(assessment=assessment)

    html = render_template(
        "reports/assessment_report.html",
        report=report,
        car=assessment.car,
        print_mode=True,
        frozen_report=bool(db.session.get(AssessmentReportSnapshot, assessment.id)),
        archived_versions=AssessmentReportVersion.query.options(load_only(AssessmentReportVersion.version, AssessmentReportVersion.created_at)).filter_by(assessment_id=assessment.id).order_by(AssessmentReportVersion.created_at.desc()).all(),
    )

    return Response(
        html,
        mimetype="text/html",
        headers={
            "Content-Disposition": f"inline; filename=assessment_{assessment.id}.html",
            "Cache-Control": "private, no-store",
        },
    )


@login_required
def assessment_report_pdf(assessment_id):
    """Download the same owner-safe finalized professional record as a PDF."""

    assessment, denied_response = _authorized_finalized_assessment(assessment_id)
    if denied_response is not None:
        return denied_response

    report = build_assessment_report(assessment=assessment)
    requested_version = request.args.get("version") or report["version"]
    archived = db.session.get(AssessmentReportVersion, (assessment.id, requested_version))
    if archived:
        pdf_bytes = archived.pdf
        if hashlib.sha256(pdf_bytes).hexdigest() != archived.sha256:
            abort(503, "Report archive integrity check failed.")
    elif request.args.get("version") or db.session.get(AssessmentReportSnapshot, assessment.id):
        abort(404, "Archived report version unavailable")
    else:
        pdf_bytes = build_assessment_pdf(report=report)
    illustrated = request.args.get("photos") == "approved"
    if illustrated:
        if not archived or requested_version != report["version"]:
            abort(404)
        from services.assessment_illustrations import illustrated_copy
        pdf_bytes = illustrated_copy(assessment, report)
    if archived:
        db.session.add(AssessmentReportAccess(assessment_id=assessment.id, user_id=current_user.id, report_version=requested_version, action="illustrated" if illustrated else "download"))
        db.session.commit()

    raw_identifier = assessment.vin or f"assessment_{assessment.id}"
    safe_identifier = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_identifier).strip("_")
    filename = f"Ajebo_Fix_Vehicle_Health_Risk_Report_{safe_identifier}_{requested_version}.pdf"

    if illustrated:
        filename = "Illustrated_" + filename
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@login_required
def acknowledge_assessment_report(assessment_id):
    assessment, denied_response = _authorized_finalized_assessment(assessment_id)
    if denied_response is not None:
        return denied_response
    if current_user.role == "admin" or not db.session.get(AssessmentReportSnapshot, assessment_id):
        abort(403)
    VehicleAssessment.query.filter_by(id=assessment_id).with_for_update().populate_existing().first_or_404()
    report = build_assessment_report(assessment=assessment)
    if request.form.get("version") != report["version"]:
        abort(409, "Report version changed. Review the current report.")
    existing = AssessmentReportAccess.query.filter_by(assessment_id=assessment_id, user_id=current_user.id, report_version=report["version"], action="acknowledged").first()
    if not existing:
        db.session.add(AssessmentReportAccess(assessment_id=assessment_id, user_id=current_user.id, report_version=report["version"], action="acknowledged"))
        db.session.commit()
    flash("Report receipt acknowledged. Repair work is not authorized.", "success")
    return redirect(url_for("assessment_reports.assessment_report", assessment_id=assessment_id))


@assessments_bp.record_once
def register_canonical_assessment_report(state):
    """Register role-neutral HTML and PDF report URLs."""

    state.app.add_url_rule("/assessments/<int:assessment_id>/acknowledge", endpoint="assessment_reports.acknowledge", view_func=acknowledge_assessment_report, methods=["POST"])
    state.app.add_url_rule(
        "/assessments/<int:assessment_id>/report",
        endpoint="assessment_reports.assessment_report",
        view_func=assessment_report,
        methods=["GET"],
    )
    state.app.add_url_rule(
        "/assessments/<int:assessment_id>/report.pdf",
        endpoint="assessment_reports.assessment_report_pdf",
        view_func=assessment_report_pdf,
        methods=["GET"],
    )


# =====================================================
# LEGACY — ADMIN-PREFIXED REPORT URL
# =====================================================


@assessments_bp.route("/<int:assessment_id>/download", methods=["GET"])
@login_required
def admin_download_assessment_pdf(assessment_id):
    """Redirect old/bookmarked report URLs to the canonical neutral HTML route."""

    return redirect(
        url_for(
            "assessment_reports.assessment_report",
            assessment_id=assessment_id,
        ),
        code=302,
    )
