"""F13 retention tests: dry run, explicit approval gate and terminal-only removal."""
from datetime import datetime, timedelta

import pytest

from extensions import db
from sharing.models import VehicleShareAudit, VehicleShareGrant
from services import vehicle_sharing_service as sharing
from services.vehicle_sharing_retention import minimize_terminal_snapshots, REDACTED
from test_authority_product_surfaces import _car, _own, _user


def test_terminal_snapshot_minimization(app, monkeypatch):
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    owner = _user(suffix=941)
    recipient = _user(suffix=942)
    car = _car(suffix=941)
    _own(owner=owner, car=car, suffix=941)
    db.session.commit()
    owner_id, recipient_id, car_id = owner.id, recipient.id, car.id
    now = datetime.utcnow()
    monkeypatch.setattr(sharing, "_now", lambda: now - timedelta(days=40))

    def issue():
        p = sharing.preview_share(actor_id=owner_id, car_id=car_id,
                                  recipient_code=sharing.enroll_recipient(actor_id=recipient_id, password="Password123"), purpose="buyer", hours=24)
        return sharing.confirm_share(actor_id=owner_id, confirmation=p["confirmation"])

    old = issue()
    sharing.redeem_share(actor_id=recipient_id, secret=old["secret"])
    sharing.revoke_share(actor_id=owner_id, reference=old["reference"])
    monkeypatch.setattr(sharing, "_now", lambda: now)
    active = issue()
    sharing.redeem_share(actor_id=recipient_id, secret=active["secret"])
    old_row = VehicleShareGrant.query.filter_by(reference=old["reference"]).one()
    original_digest = old_row.snapshot_digest
    original_snapshot = old_row.snapshot
    audit_count = VehicleShareAudit.query.count()

    assert minimize_terminal_snapshots(now=now, days=30) == {"eligible": 1, "minimized": 0}
    assert VehicleShareGrant.query.filter_by(reference=old["reference"]).one().snapshot == original_snapshot
    cli = app.test_cli_runner()
    result = cli.invoke(args=["sharing-retention", "--days", "30", "--apply"])
    assert result.exit_code != 0 and "disabled" in result.output
    result = cli.invoke(args=["sharing-retention", "--days", "30"])
    assert result.exit_code == 0 and "minimized: 0" in result.output

    assert minimize_terminal_snapshots(now=now, days=30, apply=True) == {"eligible": 1, "minimized": 1}
    db.session.expire_all()
    row = VehicleShareGrant.query.filter_by(reference=old["reference"]).one()
    assert row.snapshot == REDACTED and row.snapshot_purged_at == now
    assert row.snapshot_digest == original_digest
    assert VehicleShareAudit.query.count() == audit_count
    assert minimize_terminal_snapshots(now=now, days=30, apply=True) == {"eligible": 0, "minimized": 0}
    assert VehicleShareGrant.query.filter_by(reference=active["reference"]).one().snapshot_purged_at is None
    assert sharing.read_share(actor_id=recipient_id, reference=active["reference"])["snapshot"]["version"] == 1
    with pytest.raises(sharing.ShareUnavailable):
        sharing.read_share(actor_id=recipient_id, reference=old["reference"])
