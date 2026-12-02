"""F13 recipient-bound snapshot grants; no public routes."""
from datetime import datetime
from sqlalchemy import event, inspect
from extensions import db


class VehicleShareGrant(db.Model):
    __tablename__ = "vehicle_share_grants"
    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(36), nullable=False, unique=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id", ondelete="RESTRICT"), nullable=False)
    ownership_id = db.Column(db.Integer, db.ForeignKey("car_ownership.id", ondelete="RESTRICT"), nullable=False)
    owner_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    recipient_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    recipient_identity_digest = db.Column(db.String(64), nullable=False)
    purpose = db.Column(db.String(16), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    snapshot_version = db.Column(db.Integer, nullable=False, default=1)
    snapshot_digest = db.Column(db.String(64), nullable=False)
    snapshot = db.Column(db.JSON, nullable=False)
    snapshot_purged_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime)
    invalidated_at = db.Column(db.DateTime)
    invalidation_reason = db.Column(db.String(20))
    redeemed_at = db.Column(db.DateTime)
    last_access_at = db.Column(db.DateTime)
    __table_args__ = (
        db.Index("ix_vehicle_share_owner", "ownership_id", "created_at"),
        db.Index("ix_vehicle_share_recipient", "recipient_user_id", "expires_at"),
        db.CheckConstraint("purpose IN ('mechanic', 'buyer')", name="ck_vehicle_share_purpose"),
        db.CheckConstraint("owner_user_id <> recipient_user_id", name="ck_vehicle_share_distinct_users"),
        db.CheckConstraint("expires_at > created_at", name="ck_vehicle_share_expiry"),
        db.CheckConstraint("snapshot_version = 1", name="ck_vehicle_share_version"),
        db.CheckConstraint("length(token_hash) = 64 AND length(snapshot_digest) = 64 AND length(recipient_identity_digest) = 64", name="ck_vehicle_share_digests"),
        db.CheckConstraint("(invalidated_at IS NULL AND invalidation_reason IS NULL) OR (invalidated_at IS NOT NULL AND invalidation_reason IS NOT NULL AND invalidation_reason IN ('invalidated', 'superseded'))", name="ck_vehicle_share_invalidation"),
    )


class VehicleShareAudit(db.Model):
    __tablename__ = "vehicle_share_audit"
    id = db.Column(db.Integer, primary_key=True)
    grant_id = db.Column(db.Integer, db.ForeignKey("vehicle_share_grants.id", ondelete="RESTRICT"), nullable=False)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    action = db.Column(db.String(20), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (
        db.Index("ix_vehicle_share_audit_grant", "grant_id", "created_at"),
        db.CheckConstraint("action IN ('created', 'redeemed', 'accessed', 'revoked', 'invalidated', 'superseded')", name="ck_vehicle_share_audit_action"),
    )


@event.listens_for(VehicleShareGrant, "before_update")
def _protect_snapshot(_mapper, _connection, target):
    allowed = {"revoked_at", "invalidated_at", "invalidation_reason", "redeemed_at", "last_access_at"}
    state = inspect(target)
    if any(attr.history.has_changes() and attr.key not in allowed for attr in state.attrs):
        raise ValueError("Sharing grant identity and snapshot are immutable")
    for key in allowed - {"last_access_at"}:
        change = state.attrs[key].history
        if change.has_changes() and change.deleted and change.deleted[0] is not None:
            raise ValueError("Sharing lifecycle decisions cannot be rewritten")


@event.listens_for(VehicleShareAudit, "before_update")
@event.listens_for(VehicleShareAudit, "before_delete")
def _protect_audit(_mapper, _connection, _target):
    raise ValueError("Sharing audit is append-only")


class VehicleShareEnrollment(db.Model):
    """Short-lived recipient opt-in; no email directory lookup."""
    __tablename__ = "vehicle_share_enrollments"
    id = db.Column(db.Integer, primary_key=True)
    recipient_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    identity_digest = db.Column(db.String(64), nullable=False)
    code_hash = db.Column(db.String(64), nullable=False, unique=True)
    created_at = db.Column(db.DateTime, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    consumed_at = db.Column(db.DateTime)
    __table_args__ = (
        db.Index("ix_share_enrollment_recipient", "recipient_user_id", "expires_at"),
        db.CheckConstraint("expires_at > created_at", name="ck_share_enrollment_expiry"),
    )
