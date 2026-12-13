"""Closed-by-default staff authentication foundation for the live Prince pilot.

Only an explicitly approved, minimal workshop surface is available.
Finance and private contacts require separate release approval. Clinical and unrelated Aura routes remain closed.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import re
import secrets
from uuid import UUID

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, session, url_for,
)
from flask_login import current_user, login_fresh, login_user, logout_user
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from extensions import db

from models import User
from partnerships.prince_models import PrinceAudit, PrinceCustomer, PrinceMembership, PrinceTenant
from security.rate_limits import limiter
from security.session_registry import UserSession
from partnerships.prince_staging_portal import ALLOWED_STATIC


live_bp = Blueprint("prince_live", __name__, url_prefix="/prince-staff")
DEMO_PROJECT = "3ed38d6c-6411-4890-861b-70cea583add2"
DEMO_ENVIRONMENT = "aef601d6-38f3-4d16-99f0-aa908c87b3f2"


def _valid_id(value):
    try:
        return str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _dedicated_environment():
    project = os.getenv("PRINCE_LIVE_EXPECTED_PROJECT_ID")
    environment = os.getenv("PRINCE_LIVE_EXPECTED_ENVIRONMENT_ID")
    return (
        current_app.config.get("APP_ENV") == "prince-live-pilot"
        and not current_app.config.get("PRINCE_STAGING_LOCKDOWN", False)
        and _valid_id(project) and _valid_id(environment)
        and project != DEMO_PROJECT and environment != DEMO_ENVIRONMENT
        and project == os.getenv("RAILWAY_PROJECT_ID")
        and environment == os.getenv("RAILWAY_ENVIRONMENT_ID")
        and not current_app.config.get("AURA_PRINCE_PILOT_API_ENABLED", False)
        and os.getenv("PRINCE_STAGING_SYNTHETIC_SEED", "").strip().lower()
        not in {"true", "1", "yes", "on"}
    )


def _staff_member(user):
    if (user is None or not user.is_active or user.role != "user"
            or not user.email or user.email_verified_at is None
            or user.email.lower().startswith("prince-demo-")
            or user.email.lower().endswith(".invalid")):
        return None
    tenant = PrinceTenant.query.populate_existing().filter_by(
        slug="prince", active=True,
    ).one_or_none()
    if tenant is None:
        return None
    return PrinceMembership.query.populate_existing().filter(
        PrinceMembership.tenant_id == tenant.id,
        PrinceMembership.user_id == user.id,
        PrinceMembership.active.is_(True),
        PrinceMembership.role.in_(("principal", "operator")),
    ).one_or_none()


def _authorized_staff():
    if (not current_user.is_authenticated or not login_fresh()
            or session.get("prince_live_staff_id") != current_user.id):
        return False
    user = User.query.populate_existing().filter_by(id=current_user.id).one_or_none()
    return _staff_member(user) is not None


# Explicit route names rather than a blueprint wildcard.
WORKSHOP_ENDPOINTS = frozenset({
    "prince_pilot.operator_workspace", "prince_pilot.principal_management",
    "prince_pilot.workshop_session",
    "prince_pilot.principal_customers", "prince_pilot.principal_edit_customer",
    "prince_pilot.job_intelligence", "prince_pilot.vehicle_intelligence", "prince_pilot.decode_workshop_vin",
    "prince_pilot.record_live_clinical_preparation", "prince_pilot.withdraw_live_clinical_preparation",
    "prince_pilot.principal_edit_vehicle", "prince_pilot.principal_edit_contacts",
    "prince_pilot.intake", "prince_pilot.assigned_jobs", "prince_pilot.job_detail",
    "prince_pilot.returning_vehicle_lookup", "prince_pilot.returning_vehicle_job",
    "prince_pilot.job_entries", "prince_pilot.record_job_entry",
    "prince_pilot.principal_review_entry", "prince_pilot.principal_assign_job",
    "prince_pilot.estimate_workspace", "prince_pilot.estimate_history",
    "prince_pilot.create_estimate_version", "prince_pilot.approve_estimate",
    "prince_pilot.correct_estimate_categories",
})


AUTHORIZATION_ENDPOINTS = frozenset({
    "prince_pilot.customer_authorization_history",
    "prince_pilot.record_customer_authorization",
    "prince_pilot.principal_job_lifecycle",
    "prince_pilot.principal_transition_job",
})


FINANCE_ENDPOINTS = frozenset({
    "prince_pilot.print_estimate", "prince_pilot.customer_estimate_copy", "prince_pilot.invoice_workspace",
    "prince_pilot.invoice_detail", "prince_pilot.issue_invoice",
    "prince_pilot.create_invoice_supplement", "prince_pilot.decide_invoice_supplement",
    "prince_pilot.print_invoice_statement", "prince_pilot.print_invoice_supplement",
    "prince_pilot.payment_history", "prince_pilot.report_payment",
    "prince_pilot.review_payment", "prince_pilot.issue_receipt",
    "prince_pilot.reverse_payment_allocation", "prince_pilot.print_receipt",
    "prince_pilot.principal_finance", "prince_pilot.principal_finance_data",
})


# Only navigable HTML endpoints may redirect on session expiry; API calls,
# unknown routes, disabled surfaces and role failures still fail closed.
WORKSHOP_BROWSER_ENDPOINTS = frozenset({
    "prince_pilot.operator_workspace", "prince_pilot.principal_management",
    "prince_pilot.principal_customers", "prince_pilot.principal_edit_customer",
    "prince_pilot.estimate_workspace", "prince_pilot.job_intelligence", "prince_pilot.vehicle_intelligence",
})
FINANCE_BROWSER_ENDPOINTS = frozenset({
    "prince_pilot.print_estimate", "prince_pilot.customer_estimate_copy",
    "prince_pilot.invoice_workspace", "prince_pilot.print_receipt",
    "prince_pilot.print_invoice_statement", "prince_pilot.print_invoice_supplement",
    "prince_pilot.principal_finance",
})
STAFF_BROWSER_ENDPOINTS = frozenset({
    "prince_live.staff_accounts", "prince_live.release_setup", "prince_live.workshop_audit",
})


def _browser_login_target(endpoint, args):
    if endpoint == "prince_live.landing":
        return True
    if endpoint in STAFF_BROWSER_ENDPOINTS:
        return staff_admin_ready()
    if not args or args.get("slug") != "prince":
        return False
    return bool((endpoint in WORKSHOP_BROWSER_ENDPOINTS and workshop_release_ready())
                or (endpoint in FINANCE_BROWSER_ENDPOINTS and live_finance_ready()))


def workshop_release_ready():
    """A deployment flag alone never authorizes customer intake."""
    if (not current_app.config.get("PRINCE_LIVE_PILOT_LOCKDOWN", False)
            or not current_app.config.get("PRINCE_LIVE_WORKSHOP_APPROVED", False)
            or not _dedicated_environment()):
        return False
    approved = os.getenv("PRINCE_LIVE_PRIVACY_NOTICE_VERSION", "").strip()
    if not approved or len(approved) > 48 or approved.startswith(("demo", "synthetic")):
        return False
    tenant = PrinceTenant.query.populate_existing().filter_by(slug="prince", active=True).one_or_none()
    return bool(tenant and tenant.approved_privacy_notice_version == approved)


def live_authorization_ready():
    return bool(workshop_release_ready()
                and current_app.config.get("PRINCE_LIVE_AUTHORIZATION_APPROVED", False))


def live_finance_ready():
    return bool(live_authorization_ready()
                and current_app.config.get("PRINCE_LIVE_FINANCE_APPROVED", False))


def live_workshop_request_allowed():
    return bool(
        (request.endpoint in WORKSHOP_ENDPOINTS
         or (request.endpoint in AUTHORIZATION_ENDPOINTS and live_authorization_ready())
         or (request.endpoint in FINANCE_ENDPOINTS and live_finance_ready()))
        and request.view_args and request.view_args.get("slug") == "prince"
        and _authorized_staff() and workshop_release_ready()
    )


STAFF_ADMIN_ENDPOINTS = frozenset({
    "prince_live.staff_accounts", "prince_live.create_staff",
    "prince_live.change_own_email", "prince_live.suspend_operator",
    "prince_live.change_staff_role", "prince_live.release_setup",
    "prince_live.change_password", "prince_live.issue_recovery_code", "prince_live.approve_vehicle_details",
    "prince_live.workshop_audit", "prince_live.approve_contact_details",
})


def staff_admin_ready():
    return bool(current_app.config.get("PRINCE_LIVE_PILOT_LOCKDOWN", False)
                and current_app.config.get("PRINCE_LIVE_STAFF_ADMIN_APPROVED", False)
                and _dedicated_environment())


def _staff_admin_actor(principal=False):
    if not staff_admin_ready() or not _authorized_staff():
        abort(404)
    actor = User.query.populate_existing().filter_by(id=current_user.id).one_or_none()
    member = _staff_member(actor)
    if member is None or (principal and member.role != "principal"):
        abort(404)
    return actor, member


def _locked_staff_admin_actor(principal=False):
    actor, member = _staff_admin_actor(principal=principal)
    # Serialize account mutations within the workshop and re-check authority.
    tenant = PrinceTenant.query.populate_existing().filter_by(
        id=member.tenant_id, slug="prince", active=True,
    ).with_for_update().one_or_none()
    if tenant is None:
        abort(404)
    actor, member = _staff_admin_actor(principal=principal)
    if member.tenant_id != tenant.id:
        abort(404)
    if request.content_length and request.content_length > 8192:
        abort(413)
    password = request.form.get("current_password", "")
    if not 0 < len(password) <= 512 or not actor.check_password(password):
        abort(403, description="Current password confirmation failed.")
    return actor, member


def _staff_email(value):
    email = value.strip().lower()
    if (not 3 <= len(email) <= 120
            or re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) is None
            or email.startswith("prince-demo-")
            or email.endswith((".invalid", ".test", ".example", ".localhost"))):
        abort(400, description="Enter an independently verified email address.")
    return email


def _staff_audit(actor, member, target, action):
    db.session.add(PrinceAudit(tenant_id=member.tenant_id, actor_user_id=actor.id,
                               target_kind="staff_account", target_id=target.id,
                               action=action))


def _revoke_staff_sessions(user_id, reason):
    UserSession.query.filter_by(user_id=user_id, revoked_at=None).update({
        UserSession.revoked_at: datetime.now(timezone.utc).replace(tzinfo=None),
        UserSession.revoked_reason: reason,
    }, synchronize_session=False)


def _commit_staff_change():
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409, description="Account details conflict with an existing record.")


def register_prince_live_portal(app):
    app.register_blueprint(live_bp)

    @app.before_request
    def live_lockdown():
        if not app.config.get("PRINCE_LIVE_PILOT_LOCKDOWN", False):
            if app.config.get("APP_ENV") == "prince-live-pilot":
                abort(503)
            return None
        if not _dedicated_environment():
            abort(503)
        if request.path == "/healthz" and request.method in {"GET", "HEAD"}:
            return None
        if (request.endpoint == "static" and request.method in {"GET", "HEAD"}
                and request.path in {"/static/css/prince_live_staff.css",
                                     "/static/img/prince-workshop-logo-pilot.jpg"}):
            return None
        if request.endpoint in {"prince_live.sign_in", "prince_live.reset_password"}:
            return None
        # The intake and VIN widgets call this read-only endpoint before sending
        # customer data. An expired session is distinguishable from a disabled
        # or unknown workshop, without opening any other API or relaxing CSRF.
        if (request.endpoint == "prince_pilot.workshop_session"
                and request.method in {"GET", "HEAD"}
                and request.view_args and request.view_args.get("slug") == "prince"
                and workshop_release_ready() and not _authorized_staff()):
            return jsonify({"code": "sign_in_required"}), 401
        if (request.method in {"GET", "HEAD"}
                and "text/html" in request.headers.get("Accept", "").lower()
                and request.accept_mimetypes["text/html"] > 0
                and not _authorized_staff()
                and _browser_login_target(request.endpoint, request.view_args)):
            session["prince_login_return"] = {"endpoint": request.endpoint, "args": request.view_args or {}}
            return redirect(url_for("prince_live.sign_in"), code=303)
        if request.endpoint in {"prince_live.landing", "prince_live.sign_out"}:
            if _authorized_staff():
                return None
        if request.endpoint in STAFF_ADMIN_ENDPOINTS and staff_admin_ready() and _authorized_staff():
            return None
        if live_workshop_request_allowed():
            return None
        if (request.endpoint == "static" and request.path in ALLOWED_STATIC
                and _authorized_staff() and workshop_release_ready()):
            return None
        abort(404)

    @app.after_request
    def live_private_headers(response):
        if app.config.get("PRINCE_LIVE_PILOT_LOCKDOWN", False):
            response.headers["Cache-Control"] = "no-store, private"
            response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        return response


@live_bp.route("", methods=["GET", "POST"])
@limiter.limit("5 per minute; 15 per hour", methods=["POST"])
def sign_in():
    if not current_app.config.get("PRINCE_LIVE_PILOT_LOCKDOWN", False):
        abort(404)
    if not _dedicated_environment():
        abort(503)
    if _authorized_staff():
        return redirect(url_for("prince_live.landing"), code=303)
    if request.method == "GET":
        return render_template("partnerships/prince_live_login.html")
    if request.content_length and request.content_length > 8192:
        abort(413)
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    user = None
    if 0 < len(email) <= 120 and 0 < len(password) <= 512:
        candidates = User.query.filter(func.lower(User.email) == email).limit(2).all()
        if len(candidates) == 1:
            user = candidates[0]
    if _staff_member(user) is None or not user.check_password(password):
        return render_template("partnerships/prince_live_login.html",
                               error="Invalid staff access details."), 401
    return_target = session.get("prince_login_return")
    session.clear()
    if not login_user(user, remember=False, fresh=True):
        abort(401)
    session["prince_live_staff_id"] = user.id
    session.permanent = False
    member = _staff_member(user)
    db.session.add(PrinceAudit(tenant_id=member.tenant_id, actor_user_id=user.id,
                               action="staff_signed_in", target_kind="staff_session", target_id=user.id))
    db.session.commit()
    if isinstance(return_target, dict):
        endpoint, args = return_target.get("endpoint"), return_target.get("args")
        if isinstance(args, dict) and _browser_login_target(endpoint, args):
            if member.role == "principal" or endpoint in {"prince_pilot.operator_workspace",
                    "prince_pilot.estimate_workspace", "prince_pilot.job_intelligence", "prince_live.landing"}:
                return redirect(url_for(endpoint, **args), code=303)
    return redirect(url_for("prince_live.landing"), code=303)


@live_bp.get("/ready")
def landing():
    if not current_app.config.get("PRINCE_LIVE_PILOT_LOCKDOWN", False):
        abort(404)
    if not _dedicated_environment() or not _authorized_staff():
        abort(404)
    member = _staff_member(current_user)
    if workshop_release_ready() and member is not None:
        endpoint = ("prince_pilot.principal_management" if member.role == "principal"
                    else "prince_pilot.operator_workspace")
        return redirect(url_for(endpoint, slug="prince"), code=303)
    return render_template("partnerships/prince_live_login.html", ready=True,
                           staff_name=current_user.name, staff_role=member.role)


@live_bp.post("/sign-out")
def sign_out():
    if not current_app.config.get("PRINCE_LIVE_PILOT_LOCKDOWN", False):
        abort(404)
    if not _dedicated_environment() or not _authorized_staff():
        abort(404)
    member = _staff_member(current_user)
    db.session.add(PrinceAudit(tenant_id=member.tenant_id, actor_user_id=current_user.id,
                               action="staff_signed_out", target_kind="staff_session", target_id=current_user.id))
    db.session.commit()
    logout_user()
    session.clear()
    return redirect(url_for("prince_live.sign_in"), code=303)


@live_bp.get("/accounts")
def staff_accounts():
    actor, member = _staff_admin_actor()
    rows = []
    activity = []
    if member.role == "principal":
        rows = (db.session.query(PrinceMembership, User)
                .join(User, User.id == PrinceMembership.user_id)
                .filter(PrinceMembership.tenant_id == member.tenant_id,
                        PrinceMembership.role.in_(("principal", "operator")))
                .order_by(PrinceMembership.id).all())
        activity = (PrinceAudit.query.filter_by(tenant_id=member.tenant_id,
                                               target_kind="staff_account")
                    .order_by(PrinceAudit.id.desc()).limit(25).all())
    return render_template("partnerships/prince_live_staff.html", actor=actor,
                           principal=member.role == "principal", rows=rows, activity=activity)


@live_bp.post("/accounts/create")
@limiter.limit("5 per minute; 15 per hour")
def create_staff():
    actor, member = _locked_staff_admin_actor(principal=True)
    name = request.form.get("name", "").strip()
    email = _staff_email(request.form.get("email", ""))
    role = request.form.get("role", "")
    password = request.form.get("new_password", "")
    if (not 2 <= len(name) <= 120 or any(ord(ch) < 32 for ch in name)
            or role not in {"principal", "operator"}
            or not 16 <= len(password) <= 128 or password.isspace()
            or password != request.form.get("confirm_password", "")
            or request.form.get("identity_attested") != "yes"):
        abort(400, description="Check the staff details, password confirmation and verification.")
    if User.query.filter(func.lower(User.email) == email).first() is not None:
        abort(409, description="Account already exists.")
    user = User(name=name, email=email, role="user", is_active=True,
                phone_number="staff-" + secrets.token_hex(6),
                email_verified_at=datetime.now(timezone.utc).replace(tzinfo=None))
    user.set_password(password)
    db.session.add(user)
    try:
        db.session.flush()
        db.session.add(PrinceMembership(tenant_id=member.tenant_id, user_id=user.id,
                                        role=role, active=True))
        _staff_audit(actor, member, user, "live_staff_created")
        _commit_staff_change()
    except IntegrityError:
        db.session.rollback()
        abort(409, description="Account details conflict with an existing record.")
    flash("Staff account created successfully.", "success")
    return redirect(url_for("prince_live.staff_accounts"), code=303)


@live_bp.post("/accounts/email")
@limiter.limit("5 per minute; 15 per hour")
def change_own_email():
    actor, member = _locked_staff_admin_actor()
    email = _staff_email(request.form.get("email", ""))
    if request.form.get("identity_attested") != "yes":
        abort(400, description="Confirm control of the corrected email address.")
    if User.query.filter(func.lower(User.email) == email, User.id != actor.id).first():
        abort(409, description="Email already exists.")
    if actor.email.lower() == email:
        return redirect(url_for("prince_live.staff_accounts"), code=303)
    _clear_recovery(member)
    actor.email = email
    actor.email_verified_at = datetime.now(timezone.utc).replace(tzinfo=None)
    _revoke_staff_sessions(actor.id, "prince_staff_email_changed")
    _staff_audit(actor, member, actor, "live_staff_email_changed")
    _commit_staff_change()
    logout_user()
    session.clear()
    flash("Email updated. Sign in with your corrected email address.", "success")
    return redirect(url_for("prince_live.sign_in"), code=303)


@live_bp.post("/accounts/<int:member_id>/suspend")
@limiter.limit("5 per minute; 15 per hour")
def suspend_operator(member_id):
    actor, member = _locked_staff_admin_actor(principal=True)
    target = PrinceMembership.query.filter_by(id=member_id, tenant_id=member.tenant_id,
                                             role="operator", active=True).one_or_none()
    if target is None or target.user_id == actor.id:
        abort(404)
    user = db.session.get(User, target.user_id)
    if user is None or user.role != "user":
        abort(404)
    _clear_recovery(target)
    target.active = False
    _revoke_staff_sessions(user.id, "prince_staff_suspended")
    _staff_audit(actor, member, user, "live_staff_suspended")
    _commit_staff_change()
    flash("Operator access suspended. Existing records are preserved.", "success")
    return redirect(url_for("prince_live.staff_accounts"), code=303)


@live_bp.post("/accounts/<int:member_id>/role")
@limiter.limit("5 per minute; 15 per hour")
def change_staff_role(member_id):
    actor, member = _locked_staff_admin_actor(principal=True)
    target = PrinceMembership.query.populate_existing().filter(
        PrinceMembership.id == member_id,
        PrinceMembership.tenant_id == member.tenant_id,
        PrinceMembership.active.is_(True),
        PrinceMembership.role.in_(("principal", "operator")),
    ).one_or_none()
    # Never allow self-role changes; an independently authenticated active
    # principal must remain in charge of the tenant after any demotion.
    if target is None or target.user_id == actor.id:
        abort(404)
    user = User.query.populate_existing().filter_by(id=target.user_id).one_or_none()
    if user is None or not user.is_active or user.role != "user":
        abort(404)
    old_role = request.form.get("expected_role", "")
    new_role = request.form.get("role", "")
    if new_role not in {"principal", "operator"}:
        abort(400, description="Select an approved workshop role.")
    if old_role != target.role:
        abort(409, description="Staff role changed. Refresh the roster before trying again.")
    if request.form.get("role_confirmed") != "yes":
        abort(400, description="Confirm the selected permission change.")
    if new_role == target.role:
        return redirect(url_for("prince_live.staff_accounts"), code=303)
    # The tenant lock in _locked_staff_admin_actor serializes staff mutations.
    # The actor was freshly rechecked under that lock as an active principal.
    _clear_recovery(target)
    target.role = new_role
    _revoke_staff_sessions(user.id, "prince_staff_role_changed")
    action = ("live_staff_demoted_to_operator" if new_role == "operator"
              else "live_staff_promoted_to_principal")
    _staff_audit(actor, member, user, action)
    _commit_staff_change()
    flash("Staff role updated. The staff member must sign in again.", "success")
    return redirect(url_for("prince_live.staff_accounts"), code=303)


INITIAL_NOTICE_VERSION = "prince-notice-v1"
INITIAL_RELEASE_CHECKS = (
    ("privacy", "Prince has approved its final customer notice, legal controller identity, lawful basis, retention schedule and privacy requests procedure."),
    ("processors", "Prince and Ajebo Fix have documented their processing agreement and verified hosting and international-transfer safeguards."),
    ("backup", "The tested backup and recovery keys are securely stored, and a recurring backup and incident-response procedure is in place."),
    ("staff", "Authorized staff have correct roles, have signed in after key rotation and understand the minimum-data and customer participation procedure."),
    ("billing", "Written customer acceptance is required for chargeable work. The existing billing process remains authoritative; digital invoices and receipts are internal only."),
    ("scope", "I authorize the initial limited live pilot with one consenting customer, no private contacts or wider Aura transfer, and a review before expansion."),
)


@live_bp.route("/release", methods=["GET", "POST"])
@limiter.limit("5 per minute; 15 per hour", methods=["POST"])
def release_setup():
    actor, member = _staff_admin_actor(principal=True)
    tenant = PrinceTenant.query.populate_existing().filter_by(
        id=member.tenant_id, slug="prince", active=True,
    ).one_or_none()
    if tenant is None:
        abort(404)
    if request.method == "POST":
        actor, member = _locked_staff_admin_actor(principal=True)
        tenant = PrinceTenant.query.populate_existing().filter_by(
            id=member.tenant_id, slug="prince", active=True,
        ).with_for_update().one_or_none()
        if tenant is None:
            abort(404)
        # Initial approval only. This is not a general privacy-version
        # editor or a way to overwrite an existing live release.
        if (tenant.approved_privacy_notice_version or tenant.intake_enabled
                or PrinceCustomer.query.filter_by(tenant_id=tenant.id).first() is not None):
            abort(409, description="Initial release approval is no longer available.")
        if (current_app.config.get("PRINCE_LIVE_WORKSHOP_APPROVED")
                or current_app.config.get("PRINCE_LIVE_AUTHORIZATION_APPROVED")
                or current_app.config.get("PRINCE_LIVE_FINANCE_APPROVED")):
            abort(409, description="Complete initial acceptance before release configuration.")
        if (any(request.form.get(key) != "yes" for key, _ in INITIAL_RELEASE_CHECKS)
                or request.form.get("notice_version") != INITIAL_NOTICE_VERSION
                or request.form.get("approval_phrase", "").strip() != "APPROVE PRINCE PILOT"):
            abort(400, description="All actual prerequisites and the approval phrase are required.")
        tenant.approved_privacy_notice_version = INITIAL_NOTICE_VERSION
        tenant.intake_enabled = True
        db.session.add(PrinceAudit(tenant_id=tenant.id, actor_user_id=actor.id,
                                   action="initial_live_release_attested",
                                   target_kind="prince_tenant", target_id=tenant.id))
        _commit_staff_change()
        flash("Initial approval recorded. Workshop access remains locked until deployment release settings are applied.", "success")
        return redirect(url_for("prince_live.release_setup"), code=303)
    return render_template("partnerships/prince_live_release.html",
                           vehicle_details_approved=tenant.vehicle_details_notice_version,
                           contact_details_approved=tenant.contact_details_notice_version,
                           notice_version=INITIAL_NOTICE_VERSION,
                           checks=INITIAL_RELEASE_CHECKS,
                           approved=tenant.approved_privacy_notice_version,
                           intake_enabled=tenant.intake_enabled,
                           workshop_ready=workshop_release_ready(),
                           authorization_ready=live_authorization_ready(),
                           finance_ready=live_finance_ready())


def _clear_recovery(member):
    member.reset_code_hash = None
    member.reset_code_expires_at = None


def _checked_new_password():
    password = request.form.get("new_password", "")
    if (not 16 <= len(password) <= 128 or password.isspace()
            or password != request.form.get("confirm_password", "")):
        abort(400, description="Use matching passwords of at least 16 characters.")
    return password


def _recovery_hash(code):
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@live_bp.post("/accounts/password")
@limiter.limit("5 per minute; 15 per hour")
def change_password():
    actor, member = _locked_staff_admin_actor()
    password = _checked_new_password()
    if actor.check_password(password):
        abort(400, description="Choose a different password.")
    actor.set_password(password)
    _clear_recovery(member)
    _revoke_staff_sessions(actor.id, "prince_staff_password_changed")
    _staff_audit(actor, member, actor, "live_staff_password_changed")
    _commit_staff_change()
    logout_user()
    session.clear()
    return redirect(url_for("prince_live.sign_in"), code=303)


@live_bp.post("/accounts/<int:member_id>/recovery")
@limiter.limit("5 per minute; 15 per hour")
def issue_recovery_code(member_id):
    actor, member = _locked_staff_admin_actor(principal=True)
    target = PrinceMembership.query.populate_existing().filter_by(
        id=member_id, tenant_id=member.tenant_id, active=True).one_or_none()
    user = db.session.get(User, target.user_id) if target else None
    if not target or target.user_id == actor.id or _staff_member(user) is None:
        abort(404)
    if request.form.get("identity_attested") != "yes":
        abort(400, description="Verify the staff member in person before issuing a recovery code.")
    code = secrets.token_urlsafe(24)
    target.reset_code_hash = _recovery_hash(code)
    target.reset_code_expires_at = datetime.utcnow() + timedelta(minutes=15)
    _staff_audit(actor, member, user, "live_staff_recovery_issued")
    _commit_staff_change()
    return render_template("partnerships/prince_live_recovery.html",
                           issued_code=code, staff_name=user.name)


@live_bp.route("/reset-password", methods=["GET", "POST"])
@limiter.limit("5 per minute; 15 per hour", methods=["POST"])
def reset_password():
    if not staff_admin_ready():
        abort(404)
    if request.method == "GET":
        return render_template("partnerships/prince_live_recovery.html")
    if request.content_length and request.content_length > 8192:
        abort(413)
    password = _checked_new_password()
    email = request.form.get("email", "").strip().lower()
    code = request.form.get("recovery_code", "").strip()
    tenant = PrinceTenant.query.populate_existing().filter_by(
        slug="prince", active=True).with_for_update().one_or_none()
    user = None
    if tenant and 0 < len(email) <= 120 and 0 < len(code) <= 128:
        matches = User.query.populate_existing().filter(func.lower(User.email) == email).limit(2).all()
        if len(matches) == 1:
            user = matches[0]
    target = _staff_member(user)
    if (not target or not target.reset_code_hash or not target.reset_code_expires_at
            or target.reset_code_expires_at <= datetime.utcnow()
            or not hmac.compare_digest(target.reset_code_hash, _recovery_hash(code))):
        return render_template("partnerships/prince_live_recovery.html",
                               error="Recovery details are invalid or expired."), 400
    if user.check_password(password):
        abort(400, description="Choose a different password.")
    user.set_password(password)
    _clear_recovery(target)
    _revoke_staff_sessions(user.id, "prince_staff_password_reset")
    _staff_audit(user, target, user, "live_staff_password_reset")
    _commit_staff_change()
    if current_user.is_authenticated:
        logout_user()
    session.clear()
    return render_template("partnerships/prince_live_recovery.html", reset_complete=True)


@live_bp.post("/release/vehicle-details")
@limiter.limit("5 per minute; 15 per hour")
def approve_vehicle_details():
    from partnerships.prince_routes import VEHICLE_DETAILS_NOTICE
    actor, member = _locked_staff_admin_actor(principal=True)
    if not workshop_release_ready():
        abort(409, description="Complete the initial workshop release first.")
    tenant = PrinceTenant.query.populate_existing().filter_by(
        id=member.tenant_id, slug="prince", active=True).one_or_none()
    if tenant.vehicle_details_notice_version:
        abort(409, description="Vehicle details already approved.")
    if request.form.get("vehicle_details_attested") != "yes":
        abort(400, description="Confirm actual approval of the vehicle-details addendum.")
    tenant.vehicle_details_notice_version = VEHICLE_DETAILS_NOTICE
    db.session.add(PrinceAudit(tenant_id=tenant.id, actor_user_id=actor.id,
                               action="vehicle_details_release_attested",
                               target_kind="prince_tenant", target_id=tenant.id))
    _commit_staff_change()
    return redirect(url_for("prince_live.release_setup"), code=303)


@live_bp.post("/release/contact-details")
@limiter.limit("5 per minute; 15 per hour")
def approve_contact_details():
    from partnerships.prince_routes import CONTACT_DETAILS_NOTICE
    actor, member = _locked_staff_admin_actor(principal=True)
    if not workshop_release_ready():
        abort(409)
    tenant = PrinceTenant.query.populate_existing().filter_by(id=member.tenant_id, slug="prince", active=True).one()
    if tenant.contact_details_notice_version:
        abort(409)
    if request.form.get("contact_details_attested") != "yes":
        abort(400, description="Confirm approval of the actual customer contact addendum.")
    tenant.contact_details_notice_version = CONTACT_DETAILS_NOTICE
    db.session.add(PrinceAudit(tenant_id=tenant.id, actor_user_id=actor.id,
                               action="contact_details_release_attested",
                               target_kind="prince_tenant", target_id=tenant.id))
    _commit_staff_change()
    return redirect(url_for("prince_live.release_setup"), code=303)


@live_bp.get("/audit")
def workshop_audit():
    """Read-only, principal-only audit register. Never expose secrets or raw PII."""
    from partnerships.prince_routes import _prince_staff_names, _lagos_time
    _, member = _staff_admin_actor(principal=True)
    kinds = [row[0] for row in db.session.query(PrinceAudit.target_kind).filter_by(
        tenant_id=member.tenant_id).distinct().order_by(PrinceAudit.target_kind).all()]
    kind = request.args.get("kind", "")
    if kind and kind not in kinds:
        abort(400)
    names = _prince_staff_names(member.tenant_id)
    actor_id = request.args.get("actor", type=int)
    if actor_id is not None and actor_id not in names:
        abort(400)
    before = request.args.get("before", type=int)
    query = PrinceAudit.query.filter_by(tenant_id=member.tenant_id)
    if kind:
        query = query.filter_by(target_kind=kind)
    if actor_id is not None:
        query = query.filter_by(actor_user_id=actor_id)
    if before is not None:
        query = query.filter(PrinceAudit.id < before)
    events = query.order_by(PrinceAudit.id.desc()).limit(101).all()
    next_before = events[99].id if len(events) > 100 else None
    rows = [{"id": event.id, "action": event.action, "kind": event.target_kind,
             "target": event.target_id, "actor": names.get(event.actor_user_id, f"Account #{event.actor_user_id}"),
             "actor_id": event.actor_user_id, "date": _lagos_time(event.created_at)}
            for event in events[:100]]
    return render_template("partnerships/prince_live_audit.html", rows=rows, kinds=kinds,
                           names=names, kind=kind, actor_id=actor_id, next_before=next_before)
