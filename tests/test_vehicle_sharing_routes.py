"""HTTP-level F13 safety tests using synthetic owner and recipient sessions."""
import re
from datetime import datetime, timedelta, timezone
from html import unescape

import pytest

from extensions import db
from sharing.models import VehicleShareAudit, VehicleShareGrant
from models import CarOwnership, EventAuditLog, VehicleEvent
from services import vehicle_sharing_service as sharing
from test_authority_product_surfaces import _car, _own, _sign_in, _user


def login(app, user):
    client = app.test_client()
    with app.app_context():
        _sign_in(client, user)
    return client


def get(app, client, path):
    with app.app_context():
        return client.get(path)


def post(app, client, path, fields):
    with app.app_context():
        with client.session_transaction() as session:
            token = session.get("_csrf_token")
        assert token
        return client.post(path, data={"csrf_token": token, **fields})


def test_authenticated_sharing_lifecycle(app):
    owner = _user(suffix=871)
    recipient = _user(suffix=872)
    outsider = _user(suffix=873)
    car = _car(suffix=871)
    _own(owner=owner, car=car, suffix=871)
    db.session.commit()
    car_id, recipient_email = car.id, recipient.email
    a, b, c = [login(app, user) for user in (owner, recipient, outsider)]
    manage = f"/sharing/vehicles/{car_id}"
    assert get(app, a, manage).status_code == 404
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    assert get(app, a, manage).status_code == 200
    assert get(app, b, manage).status_code == 404
    assert get(app, c, manage).status_code == 404
    assert b"Share vehicle record" in get(app, a, f"/cars/{car_id}").data
    assert get(app, b, "/sharing/enroll").status_code == 200
    assert post(app, b, "/sharing/enroll", {"password": "Password123"}).status_code == 400
    enrollment = post(app, b, "/sharing/enroll", {"password": "Password123", "consent": "yes"})
    assert enrollment.status_code == 200
    opt_in = re.search(r'class="secret">([A-Za-z0-9_-]{43})<', enrollment.get_data(as_text=True)).group(1)
    fields = {"recipient_code": opt_in, "purpose": "buyer", "hours": "24"}
    with app.app_context():
        assert a.post(manage + "/preview", data=fields).status_code == 400
    assert post(app, c, manage + "/preview", fields).status_code == 404
    preview = post(app, a, manage + "/preview", fields)
    assert preview.status_code == 200
    assert b"Nothing has been shared yet" in preview.data
    assert b'id="preview-countdown"' in preview.data
    nonce = re.search(r'<script nonce="([^"]+)"', preview.get_data(as_text=True)).group(1)
    assert f"script-src 'nonce-{nonce}'" in preview.headers["Content-Security-Policy"]
    assert VehicleShareGrant.query.count() == 0
    confirmation = unescape(re.search(r'name="confirmation" value="([^"]+)"', preview.get_data(as_text=True)).group(1))
    assert post(app, a, "/sharing/confirm", {"confirmation": confirmation}).status_code == 400
    assert post(app, c, "/sharing/confirm", {"confirmation": confirmation, "confirm": "yes"}).status_code == 404
    issue = post(app, a, "/sharing/confirm", {"confirmation": confirmation, "confirm": "yes"})
    assert issue.status_code == 200
    secret = re.search(r'class="secret">([A-Za-z0-9_-]{43})<', issue.get_data(as_text=True)).group(1)
    row = VehicleShareGrant.query.one()
    reference = row.reference
    path = f"/sharing/records/{reference}"
    assert secret != row.token_hash
    assert get(app, b, path).status_code == 404
    assert get(app, c, "/sharing/redeem").status_code == 200
    assert post(app, c, "/sharing/redeem", {"secret": secret}).status_code == 404
    assert get(app, b, "/sharing/redeem").status_code == 200
    redeemed = post(app, b, "/sharing/redeem", {"secret": secret})
    assert redeemed.status_code == 303 and secret not in redeemed.headers["Location"]
    received = get(app, b, path)
    assert received.status_code == 200
    assert b"Shared vehicle record" in received.data and b"Under Observation" in received.data
    for private in (recipient_email.encode(), car.vin.encode(), secret.encode(), b"Advisor Actions", b"Financial records", b"rina-chat-shell"):
        assert private not in received.data
    assert received.headers["Cache-Control"] == "no-store"
    assert received.headers["Referrer-Policy"] == "no-referrer"
    assert "noindex" in received.headers["X-Robots-Tag"]
    assert "default-src 'none'" in received.headers["Content-Security-Policy"]
    assert "script-src" not in received.headers["Content-Security-Policy"]
    assert b" UTC" in received.data and b"preview-countdown" not in received.data.split(b"</style>")[1]
    assert get(app, c, path).status_code == 404
    assert reference.encode() in get(app, b, "/sharing/received").data
    assert reference.encode() not in get(app, c, "/sharing/received").data
    assert recipient_email.encode() in get(app, a, manage).data
    assert get(app, b, f"/cars/{car_id}").status_code in (302, 403, 404)
    assert post(app, b, f"/sharing/revoke/{reference}", {}).status_code == 404
    assert post(app, a, f"/sharing/revoke/{reference}", {}).status_code == 200
    assert get(app, b, path).status_code == 404
    assert b"Revoked" in get(app, a, manage).data
    assert reference.encode() not in get(app, b, "/sharing/received").data


def test_preview_rate_limit(app):
    owner = _user(suffix=881)
    recipient = _user(suffix=882)
    car = _car(suffix=881)
    _own(owner=owner, car=car, suffix=881)
    db.session.commit()
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    a = login(app, owner)
    path = f"/sharing/vehicles/{car.id}"
    assert get(app, a, path).status_code == 200
    code = sharing.enroll_recipient(actor_id=recipient.id, password="Password123")
    fields = {"recipient_code": code, "purpose": "buyer", "hours": "24"}
    # Both valid and invalid recipient lookups consume the same account budget.
    for i in range(10):
        result = post(app, a, path + "/preview", dict(fields, recipient_code=str(i) * 43))
        assert result.status_code == 404
    assert post(app, a, path + "/preview", fields).status_code == 429
    assert VehicleShareGrant.query.count() == 0


@pytest.mark.parametrize("advisor_transfer", [False, True])
def test_transfer_invalidates_grant_even_with_sharing_disabled(app, monkeypatch, advisor_transfer):
    owner = _user(suffix=901)
    recipient = _user(suffix=902)
    new_owner = _user(suffix=903)
    advisor = _user(suffix=904, role="admin")
    car = _car(suffix=901)
    ownership = _own(owner=owner, car=car, suffix=901)
    db.session.commit()
    car_id, ownership_id = car.id, ownership.id
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    preview = sharing.preview_share(actor_id=owner.id, car_id=car_id,
        recipient_code=sharing.enroll_recipient(actor_id=recipient.id, password="Password123"), purpose="buyer", hours=24)
    grant = sharing.confirm_share(actor_id=owner.id, confirmation=preview["confirmation"])
    reference = sharing.redeem_share(actor_id=recipient.id, secret=grant["secret"])
    sharing.read_share(actor_id=recipient.id, reference=reference)
    actor = advisor if advisor_transfer else owner
    browser = login(app, actor)
    from flask import url_for
    with app.test_request_context():
        path = url_for("stewardship.advisor_reassign_stewardship" if advisor_transfer else
                       "stewardship.request_stewardship_transfer", car_id=car_id)
    # Exercise the real transfer transaction, not post-commit intelligence jobs.
    monkeypatch.setattr("ownership.routes.trigger_vehicle_intelligence", lambda **kwargs: None)
    monkeypatch.setattr("ownership.routes.create_health_snapshot", lambda **kwargs: None)
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = False
    get(app, browser, "/auth/login")
    with app.app_context():
        with browser.session_transaction() as session:
            csrf = session["_csrf_token"]
        response = browser.post(path, json={"new_client_id": new_owner.id, "mileage": 47000,
            "plate_number": "AS-903-LA", "password": "Password123", "confirm_transfer": True,
            "reason": "Synthetic authorized transfer"}, headers={"X-CSRF-Token": csrf})
        assert response.status_code == 200, response.get_data(as_text=True)[:500]
    db.session.expire_all()
    row = VehicleShareGrant.query.filter_by(reference=reference).one()
    assert row.invalidation_reason == "invalidated" and row.invalidated_at is not None
    assert not db.session.get(CarOwnership, ownership_id).is_active
    event = VehicleEvent.query.filter_by(car_id=car_id, event_type=(
        "stewardship.reassigned" if advisor_transfer else "stewardship.transferred")).one()
    assert event.visibility == "internal" and event.ownership_id == ownership_id
    assert event.actor_user_id == actor.id and event.data == {}
    assert event.description is None and event.mileage is None
    audit = EventAuditLog.query.filter_by(event_id=event.id).one()
    assert audit.user_id == actor.id
    assert audit.old_data["previous_client_id"] == owner.id
    assert audit.new_data["new_client_id"] == new_owner.id
    assert VehicleShareAudit.query.filter_by(grant_id=row.id, action="invalidated",
                                             actor_user_id=actor.id).count() == 1
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    with pytest.raises(sharing.ShareUnavailable):
        sharing.read_share(actor_id=recipient.id, reference=reference)


def test_preview_expiry_recovery_only_for_current_owner(app, monkeypatch):
    owner = _user(suffix=951)
    recipient = _user(suffix=952)
    outsider = _user(suffix=953)
    car = _car(suffix=951)
    _own(owner=owner, car=car, suffix=951)
    db.session.commit()
    app.config["VEHICLE_RECORD_SHARING_ENABLED"] = True
    a, c = login(app, owner), login(app, outsider)
    path = f"/sharing/vehicles/{car.id}"
    assert get(app, a, path).status_code == 200
    assert get(app, c, "/sharing/enroll").status_code == 200
    now = datetime.utcnow()
    monkeypatch.setattr(sharing, "_now", lambda: now)
    code = sharing.enroll_recipient(actor_id=recipient.id, password="Password123")
    monkeypatch.setattr(sharing, "_now", lambda: now + timedelta(minutes=8))
    response = post(app, a, path + "/preview", {"recipient_code": code, "purpose": "buyer", "hours": "24"})
    assert response.status_code == 200
    assert b'data-seconds="120"' in response.data
    confirmation = unescape(re.search(r'name="confirmation" value="([^"]+)"', response.get_data(as_text=True)).group(1))
    monkeypatch.setattr(sharing, "_now", lambda: now + timedelta(minutes=10))
    fields = {"confirmation": confirmation, "confirm": "yes"}
    denied = post(app, c, "/sharing/confirm", fields)
    assert denied.status_code == 404 and b"Restart sharing" not in denied.data
    expired = post(app, a, "/sharing/confirm", fields)
    assert expired.status_code == 409
    assert b"Preview expired" in expired.data and b"Restart sharing" in expired.data
    assert path.encode() in expired.data and code.encode() not in expired.data
    assert VehicleShareGrant.query.count() == 0


def test_sharing_dates_are_presentation_only():
    from sharing.routes import sharing_date
    assert sharing_date("2026-12-01T16:17:42.668899") == "01 Dec 2026 · 16:17 UTC"
    assert sharing_date("2026-12-03") == "03 Dec 2026"
    assert sharing_date(datetime(2026, 12, 1, 17, 17, tzinfo=timezone(timedelta(hours=1)))) == "01 Dec 2026 · 16:17 UTC"
    assert sharing_date(None) == "Not recorded"
    assert sharing_date(None, "Not accessed") == "Not accessed"


def test_hosted_pilot_requires_explicit_both_party_eligibility(app):
    owner = _user(suffix=961)
    recipient = _user(suffix=962)
    outsider = _user(suffix=963)
    car = _car(suffix=961)
    _own(owner=owner, car=car, suffix=961)
    db.session.commit()
    owner_id, recipient_id, car_id = owner.id, recipient.id, car.id
    a, b, c = [login(app, user) for user in (owner, recipient, outsider)]
    path = f"/sharing/vehicles/{car_id}"
    app.config.update(VEHICLE_RECORD_SHARING_ENABLED=True,
                      VEHICLE_SHARING_PILOT_REQUIRED=True,
                      VEHICLE_SHARING_PILOT_ACCOUNT_IDS="")
    assert get(app, a, path).status_code == 404
    assert b"Share vehicle record" not in get(app, a, f"/cars/{car_id}").data
    for invalid in ("*", f"{owner_id},bad", ",".join(str(i) for i in range(1, 22))):
        app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = invalid
        assert not sharing.sharing_account_allowed(owner_id)
    app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = f"{owner_id},{recipient_id}"
    assert get(app, a, path).status_code == 200
    assert get(app, b, "/sharing/enroll").status_code == 200
    assert get(app, c, "/sharing/enroll").status_code == 404
    opt_in = sharing.enroll_recipient(actor_id=recipient_id, password="Password123")
    preview = sharing.preview_share(actor_id=owner_id, car_id=car_id,
                                    recipient_code=opt_in, purpose="buyer", hours=24)
    app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = str(owner_id)
    with pytest.raises(sharing.ShareUnavailable):
        sharing.confirm_share(actor_id=owner_id, confirmation=preview["confirmation"])
    assert VehicleShareGrant.query.count() == 0
    app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = f"{owner_id},{recipient_id}"
    issued = sharing.confirm_share(actor_id=owner_id, confirmation=preview["confirmation"])
    reference = sharing.redeem_share(actor_id=recipient_id, secret=issued["secret"])
    assert get(app, b, f"/sharing/records/{reference}").status_code == 200
    app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = str(owner_id)
    assert get(app, b, f"/sharing/records/{reference}").status_code == 404
    assert get(app, a, path).status_code == 200
    assert VehicleShareGrant.query.filter_by(reference=reference).one().invalidation_reason == "invalidated"
    app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = str(recipient_id)
    assert post(app, a, f"/sharing/revoke/{reference}", {}).status_code == 200
    app.config["VEHICLE_SHARING_PILOT_ACCOUNT_IDS"] = f"{owner_id},{recipient_id}"
    assert get(app, b, f"/sharing/records/{reference}").status_code == 404
