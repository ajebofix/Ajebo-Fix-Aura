"""HTTP-level F13 safety tests using synthetic owner and recipient sessions."""
import re
from html import unescape

from extensions import db
from sharing.models import VehicleShareGrant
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
    fields = {"email": recipient_email, "purpose": "buyer", "hours": "24"}
    with app.app_context():
        assert a.post(manage + "/preview", data=fields).status_code == 400
    assert post(app, c, manage + "/preview", fields).status_code == 404
    preview = post(app, a, manage + "/preview", fields)
    assert preview.status_code == 200
    assert b"Nothing has been shared yet" in preview.data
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
    fields = {"email": recipient.email, "purpose": "buyer", "hours": "24"}
    # Both valid and invalid recipient lookups consume the same account budget.
    for i in range(10):
        result = post(app, a, path + "/preview", dict(fields, email=f"missing-{i}@example.com"))
        assert result.status_code == 404
    assert post(app, a, path + "/preview", fields).status_code == 429
    assert VehicleShareGrant.query.count() == 0
