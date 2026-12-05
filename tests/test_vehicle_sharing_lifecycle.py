"""F13 lifecycle integration against canonical synthetic Aura records."""
from datetime import datetime

import pytest

from extensions import db
from models import CarFault, CarDriver
from sharing.models import VehicleShareAudit, VehicleShareGrant
from services import vehicle_sharing_service as sharing
from test_authority_product_surfaces import _car, _own, _user


@pytest.fixture
def scenario(app):
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    owner = _user(suffix=851)
    recipient = _user(suffix=852)
    outsider = _user(suffix=853)
    driver = _user(suffix=854, role="driver")
    car = _car(suffix=851)
    ownership = _own(owner=owner, car=car, suffix=851)
    db.session.add(CarDriver(car_id=car.id, user_id=driver.id, is_active=True))
    db.session.commit()
    return owner, recipient, outsider, driver, car, ownership


def preview(scenario, purpose="buyer"):
    owner, recipient, _, _, car, _ = scenario
    code = sharing.enroll_recipient(actor_id=recipient.id, password="Password123")
    return sharing.preview_share(actor_id=owner.id, car_id=car.id,
                                 recipient_code=code, purpose=purpose, hours=24)


def issue(scenario, purpose="buyer"):
    p = preview(scenario, purpose)
    owner = scenario[0]
    return p, sharing.confirm_share(actor_id=owner.id, confirmation=p["confirmation"])


@pytest.mark.parametrize("purpose", ["buyer", "mechanic"])
def test_explicit_preview_recipient_bound_lifecycle(scenario, purpose):
    owner, recipient, outsider, driver, car, _ = scenario
    p = preview(scenario, purpose)
    assert VehicleShareGrant.query.count() == 0
    for user in (outsider, driver, recipient):
        with pytest.raises(sharing.ShareUnavailable):
            sharing.confirm_share(actor_id=user.id, confirmation=p["confirmation"])
    grant = sharing.confirm_share(actor_id=owner.id, confirmation=p["confirmation"])
    with pytest.raises(sharing.ShareUnavailable):
        sharing.confirm_share(actor_id=owner.id, confirmation=p["confirmation"])
    assert VehicleShareGrant.query.count() == 1
    assert VehicleShareGrant.query.first().token_hash != grant["secret"]
    with pytest.raises(sharing.ShareUnavailable):
        sharing.read_share(actor_id=recipient.id, reference=grant["reference"])
    for user in (outsider, owner, driver):
        with pytest.raises(sharing.ShareUnavailable):
            sharing.redeem_share(actor_id=user.id, secret=grant["secret"])
    assert sharing.redeem_share(actor_id=recipient.id, secret=grant["secret"]) == grant["reference"]
    with pytest.raises(sharing.ShareUnavailable):
        sharing.redeem_share(actor_id=recipient.id, secret=grant["secret"])
    disclosed = sharing.read_share(actor_id=recipient.id, reference=grant["reference"])
    assert disclosed["snapshot"] == p["snapshot"]
    assert disclosed["snapshot"]["assessment"]["status"] == "Under Observation"
    assert "No finalized professional assessment" in str(disclosed["snapshot"])
    with pytest.raises(sharing.ShareUnavailable):
        sharing.read_share(actor_id=outsider.id, reference=grant["reference"])
    with pytest.raises(sharing.ShareUnavailable):
        sharing.revoke_share(actor_id=recipient.id, reference=grant["reference"])
    sharing.revoke_share(actor_id=owner.id, reference=grant["reference"])
    with pytest.raises(sharing.ShareUnavailable):
        sharing.read_share(actor_id=recipient.id, reference=grant["reference"])
    assert [a.action for a in VehicleShareAudit.query.order_by(VehicleShareAudit.id).all()] == [
        "created", "redeemed", "accessed", "revoked"]


def test_changed_preview_requires_confirmation(scenario):
    owner, _, _, _, car, _ = scenario
    p = preview(scenario)
    car.current_mileage += 100
    db.session.commit()
    with pytest.raises(sharing.PreviewChanged):
        sharing.confirm_share(actor_id=owner.id, confirmation=p["confirmation"])
    assert VehicleShareGrant.query.count() == 0


@pytest.mark.parametrize("change", ["transfer", "expiry", "recipient", "new_concern", "disabled"])
def test_read_rechecks_current_authority_and_record(scenario, monkeypatch, change):
    owner, recipient, outsider, _, car, ownership = scenario
    _, grant = issue(scenario)
    ref = sharing.redeem_share(actor_id=recipient.id, secret=grant["secret"])
    if change == "transfer":
        ownership.is_active = False
        ownership.end_date = datetime.utcnow()
        _own(owner=outsider, car=car, suffix=855)
    elif change == "expiry":
        monkeypatch.setattr(sharing, "_now", lambda: grant["expires_at"])
    elif change == "recipient":
        recipient.email_verified_at = None
    elif change == "new_concern":
        db.session.add(CarFault(car_id=car.id, reported_by=owner.id, source="client",
            title="PRIVATE synthetic concern", description="PRIVATE text", category="observation",
            status="reported", reported_at=datetime.utcnow()))
    else:
        from flask import current_app
        current_app.config["VEHICLE_RECORD_SHARING_ENABLED"] = False
    db.session.commit()
    with pytest.raises(sharing.ShareUnavailable):
        sharing.read_share(actor_id=recipient.id, reference=ref)
    row = VehicleShareGrant.query.filter_by(reference=ref).one()
    if change in {"transfer", "recipient", "new_concern"}:
        assert row.invalidation_reason == ("superseded" if change == "new_concern" else "invalidated")
    if change == "transfer":
        with pytest.raises(sharing.ShareUnavailable):
            preview(scenario)


def test_disabled_and_nonowner_preview_denied(scenario):
    owner, recipient, outsider, driver, car, _ = scenario
    for actor in (outsider, driver, recipient):
        with pytest.raises(sharing.ShareUnavailable):
            sharing.preview_share(actor_id=actor.id, car_id=car.id, recipient_code='x' * 43,
                                  purpose="buyer", hours=24)
    from flask import current_app
    current_app.config["VEHICLE_RECORD_SHARING_ENABLED"] = False
    with pytest.raises(sharing.ShareUnavailable):
        preview(scenario)


def test_rina_sharing_guidance_is_read_only_and_authority_scoped(scenario):
    from flask import current_app
    owner, recipient, outsider, driver, car, _ = scenario
    guidance = sharing.sharing_guidance_context
    assert guidance(actor_id=owner.id, car_id=car.id, authority="owner") == {"available": True}
    for user, authority in ((recipient, "owner"), (outsider, "owner"), (driver, "driver"),
                            (owner, "advisor"), (owner, "administrator")):
        assert guidance(actor_id=user.id, car_id=car.id, authority=authority) == {"available": False}
    current_app.config["VEHICLE_RECORD_SHARING_ENABLED"] = False
    assert guidance(actor_id=owner.id, car_id=car.id, authority="owner") == {"available": False}
    assert VehicleShareGrant.query.count() == 0
    assert VehicleShareAudit.query.count() == 0


def test_recipient_opt_in_is_required_and_one_use(scenario):
    owner, recipient, _, _, car, _ = scenario
    with pytest.raises(sharing.ShareUnavailable):
        sharing.enroll_recipient(actor_id=recipient.id, password="incorrect")
    old = sharing.enroll_recipient(actor_id=recipient.id, password="Password123")
    code = sharing.enroll_recipient(actor_id=recipient.id, password="Password123")
    def attempt(value):
        return sharing.preview_share(actor_id=owner.id, car_id=car.id, recipient_code=value,
                                     purpose="buyer", hours=24)
    for invalid in (recipient.email, old, "x" * 43):
        with pytest.raises(sharing.ShareUnavailable):
            attempt(invalid)
    first, second = attempt(code), attempt(code)
    sharing.confirm_share(actor_id=owner.id, confirmation=first["confirmation"])
    with pytest.raises(sharing.ShareUnavailable):
        sharing.confirm_share(actor_id=owner.id, confirmation=second["confirmation"])
    with pytest.raises(sharing.ShareUnavailable):
        attempt(code)
    assert VehicleShareGrant.query.count() == 1


@pytest.mark.parametrize("change", ["expired", "password", "disabled"])
def test_opt_in_rechecked_before_confirmation(scenario, monkeypatch, change):
    from datetime import timedelta
    owner, recipient, _, _, car, _ = scenario
    code = sharing.enroll_recipient(actor_id=recipient.id, password="Password123")
    p = sharing.preview_share(actor_id=owner.id, car_id=car.id, recipient_code=code,
                              purpose="buyer", hours=24)
    if change == "expired":
        now = datetime.utcnow()
        monkeypatch.setattr(sharing, "_now", lambda: now + timedelta(minutes=11))
    elif change == "password":
        recipient.set_password("DifferentPassword123")
        db.session.commit()
    else:
        from flask import current_app
        current_app.config["VEHICLE_RECORD_SHARING_ENABLED"] = False
    with pytest.raises(sharing.ShareUnavailable):
        sharing.confirm_share(actor_id=owner.id, confirmation=p["confirmation"])
    assert VehicleShareGrant.query.count() == 0
