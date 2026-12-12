from flask import (
    Blueprint,
    Response,
    flash,
    redirect,
    url_for,
    render_template,
)
from flask_login import login_required, current_user

from models import (
    VehicleAssessment,
    CarOwnership,
)
from services.assessment_report_builder import build_assessment_report

cars_assessments_bp = Blueprint(
    "car_assessments",
    __name__,
    url_prefix="/cars/assessments",
)


# =====================================================
# 🔒 CLIENT — DOWNLOAD ASSESSMENT PDF
# =====================================================


@cars_assessments_bp.route("/<int:assessment_id>/download", methods=["GET"])
@login_required
def client_download_assessment_pdf(assessment_id):

    return redirect(url_for("assessment_reports.assessment_report", assessment_id=assessment_id))
