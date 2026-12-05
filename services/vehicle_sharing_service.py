"""F13 grant lifecycle. Call only with server-authenticated actor IDs.

Each public operation owns its transaction; callers must not mix unrelated
pending writes into the sharing transaction. No HTTP endpoints in this module.
"""
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import uuid4
import hmac
import re

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Car, CarOwnership, User
from sharing.models import VehicleShareAudit, VehicleShareGrant, VehicleShareEnrollment
from services.vehicle_intelligence import calculate_vehicle_health
from services.vehicle_sharing_policy import (
    PURPOSES, expiration_at, issue_secret, secret_digest, snapshot_digest,
    disclosure_projection, grant_state,
)

PREVIEW_MAX_AGE = 600
MAX_ACTIVE_GRANTS = 20


class ShareUnavailable(Exception):
    """Generic denial; do not reveal account or grant existence externally."""


class PreviewChanged(ShareUnavailable):
    """Owner must preview again before confirming."""


class PreviewExpired(ShareUnavailable):
    """Only an authenticated current owner may receive a restart link."""

    def __init__(self, car_id):
        super().__init__("Preview expired")
        self.car_id = car_id


def _enabled():
    if not current_app.config.get("VEHICLE_RECORD_SHARING_ENABLED", False):
        raise ShareUnavailable("Sharing unavailable")


def sharing_account_allowed(actor_id):
    """A hosted non-QA release requires a bounded explicit account allowlist.

    This is an additional pilot gate, never a substitute for record authority.
    Reject malformed, empty or oversized configuration in full.
    """
    if not current_app.config.get("VEHICLE_RECORD_SHARING_ENABLED", False):
        return False
    if not current_app.config.get("VEHICLE_SHARING_PILOT_REQUIRED", True):
        return True
    raw = current_app.config.get("VEHICLE_SHARING_PILOT_ACCOUNT_IDS", "")
    if not isinstance(raw, str) or len(raw) > 420:
        return False
    ids = [part.strip() for part in raw.split(",")]
    if not 1 <= len(ids) <= 20 or any(not re.fullmatch(r"[1-9][0-9]{0,18}", value) for value in ids):
        return False
    return str(actor_id) in ids


def _now():
    return datetime.utcnow()


def _user(user_id):
    return User.query.filter_by(id=user_id).populate_existing().first()


def _verified(user):
    return bool(user and user.is_active and user.email_verified_at and
                (user.email or "").strip())


def _identity(user):
    if not _verified(user):
        return None
    key = current_app.config["SECRET_KEY"]
    if isinstance(key, str):
        key = key.encode("utf-8")
    # Bind to the current verified identity and credential state, not email alone.
    value = f"f13:recipient:{user.id}:{user.email.strip().lower()}:{user.email_verified_at.isoformat()}:{user.password_hash}"
    return hmac.new(key, value.encode("utf-8"), sha256).hexdigest()


def _ownerships(car_id):
    return CarOwnership.query.filter_by(car_id=car_id, is_active=True).order_by(
        CarOwnership.id).populate_existing().all()


def _car(car_id):
    # Serialize sharing operations for one vehicle. Other canonical writers
    # must be assessed separately for cross-workflow concurrency guarantees.
    return Car.query.filter_by(id=car_id).populate_existing().with_for_update().first()


def _owner_scope(actor_id, car_id):
    _enabled()
    car = _car(car_id)
    owner = _user(actor_id)
    active = _ownerships(car_id)
    if not sharing_account_allowed(actor_id) or not car or not _verified(owner) or owner.role != "user" or len(active) != 1 or active[0].user_id != actor_id:
        raise ShareUnavailable("Sharing unavailable")
    return car, active[0]


def enroll_recipient(*, actor_id, password):
    """Recipient explicitly opts in using current account credentials.
    This proves control of an authenticated Aura account, not mailbox ownership.
    """
    try:
        _enabled()
        user = User.query.filter_by(id=actor_id).populate_existing().with_for_update().first()
        if not sharing_account_allowed(actor_id) or not _verified(user) or not isinstance(password, str) or len(password) > 256 or not user.check_password(password):
            raise ShareUnavailable("Enrollment unavailable")
        now = _now()
        # Cancel earlier unused opt-ins on the same account. No grant changes.
        for previous in VehicleShareEnrollment.query.filter_by(recipient_user_id=actor_id, consumed_at=None).filter(
                VehicleShareEnrollment.expires_at > now).with_for_update().all():
            previous.consumed_at = now
        code, digest = issue_secret()
        row = VehicleShareEnrollment(recipient_user_id=actor_id, identity_digest=_identity(user),
            code_hash=digest, created_at=now, expires_at=now + timedelta(minutes=10))
        db.session.add(row)
        db.session.commit()
        return code
    except (ValueError, IntegrityError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Enrollment unavailable") from None


def _enrollment(row, owner_id):
    now = _now()
    if not row or row.consumed_at is not None or now >= row.expires_at or row.recipient_user_id == owner_id or not sharing_account_allowed(row.recipient_user_id):
        raise ShareUnavailable("Recipient unavailable")
    recipient = _user(row.recipient_user_id)
    identity = _identity(recipient)
    if not identity or not hmac.compare_digest(identity, row.identity_digest):
        raise ShareUnavailable("Recipient unavailable")
    return recipient


def _projection(car, ownership, purpose):
    return disclosure_projection(car, calculate_vehicle_health(car, ownership, include_trace=True), purpose)


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="aura-f13-preview-v1")


def preview_share(*, actor_id, car_id, recipient_code, purpose, hours):
    """Return a display projection and a short-lived signed confirmation token."""
    try:
        car, ownership = _owner_scope(actor_id, car_id)
        enrollment = VehicleShareEnrollment.query.filter_by(code_hash=secret_digest(recipient_code)).first()
        recipient = _enrollment(enrollment, actor_id)
        expiration_at(_now(), hours)
        if purpose not in PURPOSES:
            raise ShareUnavailable("Sharing unavailable")
        projection = _projection(car, ownership, purpose)
        deadline = min(enrollment.expires_at, _now() + timedelta(seconds=PREVIEW_MAX_AGE))
        if _now() >= deadline:
            raise ShareUnavailable("Sharing unavailable")
        payload = {"deadline": deadline.isoformat(), "reference": str(uuid4()), "owner": actor_id, "car": car.id,
                   "ownership": ownership.id, "recipient": recipient.id, "enrollment": enrollment.id,
                   "identity": _identity(recipient), "purpose": purpose,
                   "hours": hours, "digest": snapshot_digest(projection)}
        result = {"snapshot": projection, "confirmation": _serializer().dumps(payload),
                  "recipient_email": recipient.email, "hours": hours, "expires_at": deadline,
                  "remaining_seconds": max(0, int((deadline - _now()).total_seconds()))}
        db.session.rollback()  # read only; release vehicle lock
        return result
    except (ValueError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Sharing unavailable") from None


def _audit(row, actor_id, action, now):
    db.session.add(VehicleShareAudit(grant_id=row.id, actor_user_id=actor_id,
                                   action=action, created_at=now))


def confirm_share(*, actor_id, confirmation):
    """Explicit owner confirmation. Only the signed preview can choose scope."""
    try:
        _enabled()
        if not isinstance(confirmation, str) or len(confirmation) > 4096:
            raise ShareUnavailable("Sharing unavailable")
        signature_expired = False
        try:
            data = _serializer().loads(confirmation, max_age=PREVIEW_MAX_AGE)
        except SignatureExpired:
            # Recover only a valid signed payload, then independently prove the
            # same current owner before exposing a vehicle-specific restart link.
            data = _serializer().loads(confirmation)
            signature_expired = True
        if not isinstance(data, dict) or data.get("owner") != actor_id:
            raise ShareUnavailable("Sharing unavailable")
        car, ownership = _owner_scope(actor_id, data["car"])
        if ownership.id != data["ownership"]:
            raise ShareUnavailable("Sharing unavailable")
        deadline = datetime.fromisoformat(data["deadline"])
        if signature_expired or _now() >= deadline:
            raise PreviewExpired(car.id)
        enrollment = VehicleShareEnrollment.query.filter_by(id=data["enrollment"]).populate_existing().with_for_update().first()
        if _now() >= deadline:
            raise PreviewExpired(car.id)
        recipient = _enrollment(enrollment, actor_id)
        if recipient.id != data["recipient"]:
            raise PreviewChanged("Preview again")
        identity = _identity(recipient)
        if (ownership.id != data["ownership"] or not identity or recipient.id == actor_id
                or not hmac.compare_digest(identity, data["identity"])):
            raise PreviewChanged("Preview again")
        projection = _projection(car, ownership, data["purpose"])
        digest = snapshot_digest(projection)
        if not hmac.compare_digest(digest, data["digest"]):
            raise PreviewChanged("Preview again")
        now = _now()
        if now >= deadline or now >= enrollment.expires_at:
            raise PreviewExpired(car.id)
        count = VehicleShareGrant.query.filter_by(ownership_id=ownership.id,
            revoked_at=None, invalidated_at=None).filter(VehicleShareGrant.expires_at > now).count()
        if count >= MAX_ACTIVE_GRANTS:
            raise ShareUnavailable("Sharing unavailable")
        secret, token_hash = issue_secret()
        row = VehicleShareGrant(reference=data["reference"], car_id=car.id,
            ownership_id=ownership.id, owner_user_id=actor_id, recipient_user_id=recipient.id,
            recipient_identity_digest=identity, purpose=data["purpose"], token_hash=token_hash,
            snapshot_version=projection["version"], snapshot_digest=digest, snapshot=projection,
            created_at=now, expires_at=expiration_at(now, data["hours"]))
        enrollment.consumed_at = now
        db.session.add(row)
        db.session.flush()
        _audit(row, actor_id, "created", now)
        result = {"reference": row.reference, "secret": secret, "expires_at": row.expires_at, "car_id": car.id}
        db.session.commit()
        return result
    except (PreviewChanged, PreviewExpired):
        db.session.rollback()
        raise
    except (BadSignature, KeyError, TypeError, ValueError, IntegrityError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Sharing unavailable") from None


def _locked_grant(actor_id, *, reference=None, token_hash=None, owner=False):
    _enabled()
    if reference is not None:
        if not isinstance(reference, str) or len(reference) != 36:
            raise ShareUnavailable("Sharing unavailable")
        query = VehicleShareGrant.query.filter_by(reference=reference)
    elif token_hash is not None:
        query = VehicleShareGrant.query.filter_by(token_hash=token_hash)
    else:
        raise ShareUnavailable("Sharing unavailable")
    query = query.filter_by(**({"owner_user_id": actor_id} if owner else {"recipient_user_id": actor_id}))
    candidate = query.first()
    if not candidate:
        raise ShareUnavailable("Sharing unavailable")
    car = _car(candidate.car_id)
    row = query.populate_existing().with_for_update().first()
    if not car or not row:
        raise ShareUnavailable("Sharing unavailable")
    return car, row


def _state(car, row, now):
    if row.revoked_at is not None:
        return "revoked"
    if now >= row.expires_at:
        return "expired"
    if row.invalidated_at is not None:
        return row.invalidation_reason or "invalidated"
    if row.snapshot_purged_at is not None:
        return "invalidated"
    active = _ownerships(car.id)
    owner = _user(row.owner_user_id)
    recipient = _user(row.recipient_user_id)
    identity = _identity(recipient)
    valid_identity = bool(sharing_account_allowed(row.recipient_user_id) and identity and hmac.compare_digest(identity, row.recipient_identity_digest))
    ownerships = [(o.id, o.user_id) for o in active] if sharing_account_allowed(row.owner_user_id) and _verified(owner) and owner.role == "user" else []
    current_digest = None
    if (row.revoked_at is None and now < row.expires_at and
            ownerships == [(row.ownership_id, row.owner_user_id)] and valid_identity):
        current_digest = snapshot_digest(_projection(car, active[0], row.purpose))
        if row.snapshot_version != 1 or snapshot_digest(row.snapshot) != row.snapshot_digest:
            current_digest = None
    return grant_state(now=now, expires_at=row.expires_at, revoked_at=row.revoked_at,
        ownership_id=row.ownership_id, owner_id=row.owner_user_id, active_ownerships=ownerships,
        recipient_id=row.recipient_user_id, recipient_active=bool(recipient and recipient.is_active),
        recipient_verified=valid_identity, stored_digest=row.snapshot_digest, current_digest=current_digest)


def _check(car, row, actor_id, now):
    state = _state(car, row, now)
    if state == "active":
        return
    if state in {"invalidated", "superseded"} and row.invalidated_at is None:
        row.invalidated_at = now
        row.invalidation_reason = state
        _audit(row, actor_id, state, now)
        db.session.commit()
    raise ShareUnavailable("Sharing unavailable")


def redeem_share(*, actor_id, secret):
    """Redeem only as the bound recipient; never creates canonical access."""
    try:
        car, row = _locked_grant(actor_id, token_hash=secret_digest(secret))
        now = _now()
        _check(car, row, actor_id, now)
        if row.redeemed_at is not None:
            raise ShareUnavailable("Sharing unavailable")
        row.redeemed_at = now
        _audit(row, actor_id, "redeemed", now)
        reference = row.reference
        db.session.commit()
        return reference
    except (ValueError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Sharing unavailable") from None


def read_share(*, actor_id, reference):
    """Return fixed disclosure only after all current permission checks."""
    try:
        car, row = _locked_grant(actor_id, reference=reference)
        now = _now()
        _check(car, row, actor_id, now)
        if row.redeemed_at is None:
            raise ShareUnavailable("Sharing unavailable")
        row.last_access_at = now
        _audit(row, actor_id, "accessed", now)
        result = {"reference": row.reference, "snapshot": row.snapshot,
                  "created_at": row.created_at, "expires_at": row.expires_at}
        db.session.commit()
        return result
    except (ValueError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Sharing unavailable") from None


def revoke_share(*, actor_id, reference):
    """Original author may withdraw even after ownership changes."""
    try:
        _, row = _locked_grant(actor_id, reference=reference, owner=True)
        if not _verified(_user(actor_id)):
            raise ShareUnavailable("Sharing unavailable")
        car_id = row.car_id
        if row.revoked_at is None:
            now = _now()
            row.revoked_at = now
            _audit(row, actor_id, "revoked", now)
        db.session.commit()
        return car_id
    except (ValueError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Sharing unavailable") from None


def owner_shares(*, actor_id, car_id):
    """Bounded owner management projection; never returns credentials or snapshots."""
    try:
        car, ownership = _owner_scope(actor_id, car_id)
        now = _now()
        query = VehicleShareGrant.query.filter_by(car_id=car.id, ownership_id=ownership.id, owner_user_id=actor_id)
        active = query.filter_by(revoked_at=None, invalidated_at=None).filter(VehicleShareGrant.expires_at > now)
        rows = active.order_by(VehicleShareGrant.created_at.desc(), VehicleShareGrant.id.desc()).all()
        recent = query.order_by(VehicleShareGrant.created_at.desc(), VehicleShareGrant.id.desc()).limit(50).all()
        seen = {row.id for row in rows}
        rows.extend(row for row in recent if row.id not in seen)
        rows = rows[:50]
        result = []
        for row in rows:
            state = _state(car, row, now)
            if state in {"invalidated", "superseded"} and row.invalidated_at is None:
                row.invalidated_at = now
                row.invalidation_reason = state
                _audit(row, actor_id, state, now)
            recipient = _user(row.recipient_user_id)
            identity = _identity(recipient)
            email = recipient.email if identity and hmac.compare_digest(identity, row.recipient_identity_digest) else None
            result.append({"reference": row.reference, "purpose": row.purpose, "recipient_email": email,
                           "created_at": row.created_at, "expires_at": row.expires_at,
                           "last_access_at": row.last_access_at, "state": state,
                           "redeemed": row.redeemed_at is not None})
        db.session.commit()
        return result
    except (ValueError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Sharing unavailable") from None


def recipient_shares(*, actor_id):
    """List redeemed, still authorized references without exposing any snapshots."""
    try:
        _enabled()
        if not sharing_account_allowed(actor_id) or not _verified(_user(actor_id)):
            raise ShareUnavailable("Sharing unavailable")
        now = _now()
        rows = VehicleShareGrant.query.filter_by(recipient_user_id=actor_id, revoked_at=None,
            invalidated_at=None).filter(VehicleShareGrant.redeemed_at.isnot(None),
            VehicleShareGrant.expires_at > now).order_by(VehicleShareGrant.created_at.desc()).limit(50).all()
        references = [(r.reference, r.car_id) for r in rows]
        result = []
        for reference, car_id in sorted(references, key=lambda pair: pair[1]):
            car = _car(car_id)
            row = VehicleShareGrant.query.filter_by(reference=reference, recipient_user_id=actor_id).populate_existing().with_for_update().first()
            if not car or not row:
                continue
            state = _state(car, row, now)
            if state == "active" and row.redeemed_at:
                result.append({"reference": row.reference, "purpose": row.purpose,
                               "created_at": row.created_at, "expires_at": row.expires_at})
            elif state in {"invalidated", "superseded"} and row.invalidated_at is None:
                row.invalidated_at = now
                row.invalidation_reason = state
                _audit(row, actor_id, state, now)
        db.session.commit()
        return result
    except (ValueError, ShareUnavailable):
        db.session.rollback()
        raise ShareUnavailable("Sharing unavailable") from None


def invalidate_vehicle_shares_on_transfer(*, car_id, actor_id):
    """Called inside canonical transfer transaction AFTER locking the vehicle.

    Never commit here: transfer and invalidation must succeed or fail together.
    Runs even when the sharing feature flag is off, so reenabling it cannot
    restore grants issued before a transfer.
    """
    now = _now()
    rows = VehicleShareGrant.query.filter_by(car_id=car_id, revoked_at=None,
        invalidated_at=None).filter(VehicleShareGrant.expires_at > now).order_by(
        VehicleShareGrant.id).populate_existing().with_for_update().all()
    for row in rows:
        row.invalidated_at = now
        row.invalidation_reason = "invalidated"
        _audit(row, actor_id, "invalidated", now)


def sharing_guidance_context(*, actor_id, car_id, authority):
    """Read-only product guidance; never expose grant metadata or credentials."""
    if authority != "owner" or not sharing_account_allowed(actor_id):
        return {"available": False}
    owner = _user(actor_id)
    active = _ownerships(car_id)
    available = bool(_verified(owner) and owner.role == "user" and len(active) == 1
                     and active[0].user_id == actor_id)
    return {"available": available}
