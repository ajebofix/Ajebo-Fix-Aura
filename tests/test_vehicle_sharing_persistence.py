"""F13 persistence: synthetic grants, immutable scope and append-only audit."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from extensions import db
from sharing.models import VehicleShareAudit, VehicleShareGrant
from services.vehicle_sharing_policy import issue_secret, snapshot_digest
from test_authority_product_surfaces import _car, _own, _user


def make_grant():
    owner = _user(suffix=813)
    recipient = _user(suffix=814)
    car = _car(suffix=813)
    ownership = _own(owner=owner, car=car, suffix=813)
    db.session.flush()
    now = datetime.utcnow()
    secret, digest = issue_secret()
    snapshot = {"version": 1, "purpose": "buyer", "limitations": ["Synthetic partial record"]}
    row = VehicleShareGrant(
        reference=str(uuid4()), car_id=car.id, ownership_id=ownership.id,
        owner_user_id=owner.id, recipient_user_id=recipient.id,
        recipient_identity_digest="a" * 64, purpose="buyer", token_hash=digest,
        snapshot_version=1, snapshot=snapshot, snapshot_digest=snapshot_digest(snapshot),
        created_at=now, expires_at=now + timedelta(days=7),
    )
    db.session.add(row)
    db.session.commit()
    return row, secret


def test_snapshot_immutable_and_audit_append_only(app):
    row, secret = make_grant()
    assert secret != row.token_hash and secret not in str(row.snapshot)
    audit = VehicleShareAudit(grant_id=row.id, actor_user_id=row.owner_user_id, action="created")
    db.session.add(audit)
    db.session.commit()
    row.purpose = "mechanic"
    with pytest.raises(ValueError, match="immutable"):
        db.session.commit()
    db.session.rollback()
    assert row.purpose == "buyer"
    audit.action = "revoked"
    with pytest.raises(ValueError, match="append-only"):
        db.session.commit()
    db.session.rollback()
    row.revoked_at = datetime.utcnow()
    db.session.commit()
    assert row.revoked_at is not None
    row.revoked_at = None
    with pytest.raises(ValueError, match="cannot be rewritten"):
        db.session.commit()
    db.session.rollback()


def test_database_rejects_invalid_grant(app):
    row, _ = make_grant()
    # Core SQL intentionally bypasses ORM immutability to verify DB constraints.
    with pytest.raises(IntegrityError):
        db.session.execute(VehicleShareGrant.__table__.update().where(
            VehicleShareGrant.id == row.id).values(purpose="custom"))
        db.session.commit()
    db.session.rollback()
    with pytest.raises(IntegrityError):
        db.session.execute(VehicleShareGrant.__table__.update().where(
            VehicleShareGrant.id == row.id).values(invalidated_at=datetime.utcnow()))
        db.session.commit()
    db.session.rollback()
