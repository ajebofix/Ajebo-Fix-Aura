"""F13 authenticated sharing surfaces. Default off; no public bearer access."""
from datetime import datetime, timezone
from secrets import token_urlsafe

from flask import Blueprint, abort, current_app, g, render_template, request, redirect, url_for
from flask_login import current_user, login_required
from flask_limiter.util import get_remote_address

from security.rate_limits import limiter
from services import vehicle_sharing_service as service
from services.vehicle_sharing_policy import PURPOSES

sharing_bp = Blueprint("vehicle_sharing", __name__, url_prefix="/sharing")


def account_key():
    return "f13-account:" + str(current_user.get_id() if current_user.is_authenticated else get_remote_address())


@sharing_bp.before_request
def gate():
    if not current_app.config.get("VEHICLE_RECORD_SHARING_ENABLED", False):
        abort(404)
    if (current_user.is_authenticated and request.endpoint != "vehicle_sharing.revoke"
            and not service.sharing_account_allowed(current_user.id)):
        abort(404)


@sharing_bp.app_template_global("sharing_account_allowed")
def template_sharing_account_allowed(actor_id):
    return service.sharing_account_allowed(actor_id)


@sharing_bp.errorhandler(404)
def unavailable(_error):
    return render_template("sharing/page.html", mode="unavailable", purposes=PURPOSES), 404


@sharing_bp.app_template_filter("sharing_date")
def sharing_date(value, missing="Not recorded"):
    """Presentation only; preserve original timestamps in the signed snapshot."""
    if value is None or value == "":
        return missing
    if isinstance(value, str):
        try:
            if len(value) == 10:
                return datetime.fromisoformat(value).strftime("%d %b %Y")
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return missing
    if not isinstance(value, datetime):
        return missing
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.strftime("%d %b %Y · %H:%M UTC")


def page(mode, **kwargs):
    if mode == "preview":
        g.sharing_preview_nonce = token_urlsafe(24)
        kwargs["preview_nonce"] = g.sharing_preview_nonce
    return render_template("sharing/page.html", mode=mode, purposes=PURPOSES, **kwargs)


@sharing_bp.get("/vehicles/<int:car_id>")
@login_required
@limiter.limit("30 per hour", key_func=account_key)
def manage(car_id):
    try:
        return page("manage", car_id=car_id, grants=service.owner_shares(actor_id=current_user.id, car_id=car_id))
    except service.ShareUnavailable:
        abort(404)


@sharing_bp.post("/vehicles/<int:car_id>/preview")
@login_required
@limiter.limit("10 per hour", key_func=account_key)
@limiter.limit("30 per hour", key_func=get_remote_address)
def preview(car_id):
    try:
        result = service.preview_share(actor_id=current_user.id, car_id=car_id,
            recipient_code=request.form.get("recipient_code", ""), purpose=request.form.get("purpose", ""),
            hours=int(request.form.get("hours", "")))
        return page("preview", car_id=car_id, preview=result, snapshot=result["snapshot"])
    except (ValueError, service.ShareUnavailable):
        return page("unavailable"), 404


@sharing_bp.post("/confirm")
@login_required
@limiter.limit("10 per hour", key_func=account_key)
@limiter.limit("30 per hour", key_func=get_remote_address)
def confirm():
    if request.form.get("confirm") != "yes":
        abort(400)
    try:
        result = service.confirm_share(actor_id=current_user.id, confirmation=request.form.get("confirmation"))
        return page("issued", issued=result)
    except service.PreviewExpired as exc:
        return page("expired", car_id=exc.car_id), 409
    except service.PreviewChanged:
        return page("changed"), 409
    except service.ShareUnavailable:
        abort(404)


@sharing_bp.post("/revoke/<reference>")
@login_required
@limiter.limit("30 per hour", key_func=account_key)
def revoke(reference):
    try:
        car_id = service.revoke_share(actor_id=current_user.id, reference=reference)
        return page("revoked", car_id=car_id)
    except service.ShareUnavailable:
        abort(404)


@sharing_bp.route("/redeem", methods=["GET", "POST"])
@login_required
@limiter.limit("30 per hour", key_func=account_key)
@limiter.limit("10 per hour", key_func=account_key, methods=["POST"])
@limiter.limit("30 per hour", key_func=get_remote_address, methods=["POST"])
def redeem():
    if request.method == "GET":
        return page("redeem")
    try:
        reference = service.redeem_share(actor_id=current_user.id, secret=request.form.get("secret"))
        return redirect(url_for("vehicle_sharing.record", reference=reference), code=303)
    except service.ShareUnavailable:
        abort(404)


@sharing_bp.get("/records/<reference>")
@login_required
@limiter.limit("60 per hour", key_func=account_key)
@limiter.limit("120 per hour", key_func=get_remote_address)
def record(reference):
    try:
        result = service.read_share(actor_id=current_user.id, reference=reference)
        return page("record", record=result, snapshot=result["snapshot"])
    except service.ShareUnavailable:
        abort(404)


@sharing_bp.get("/received")
@login_required
@limiter.limit("30 per hour", key_func=account_key)
def received():
    try:
        return page("received", grants=service.recipient_shares(actor_id=current_user.id))
    except service.ShareUnavailable:
        abort(404)


@sharing_bp.route("/enroll", methods=["GET", "POST"])
@login_required
@limiter.limit("30 per hour", key_func=account_key)
@limiter.limit("5 per hour", key_func=account_key, methods=["POST"])
@limiter.limit("15 per hour", key_func=get_remote_address, methods=["POST"])
def enroll():
    if request.method == "GET":
        return page("enroll")
    if request.form.get("consent") != "yes":
        abort(400)
    try:
        code = service.enroll_recipient(actor_id=current_user.id, password=request.form.get("password", ""))
        return page("enrolled", enrollment_code=code)
    except service.ShareUnavailable:
        abort(404)
