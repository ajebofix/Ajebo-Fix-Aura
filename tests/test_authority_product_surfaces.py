from __future__ import annotations

from datetime import datetime
from pathlib import Path

from extensions import db
from models import Car, CarDriver, CarOwnership, User


PASSWORD = "Password123"
ROOT = Path(__file__).resolve().parents[1]


def _source(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _user(*, suffix: int, role: str = "user") -> User:
    user = User(
        name=f"Authority Surface User {suffix}",
        email=f"authority-surface-{suffix}@example.com",
        phone_number=f"0800820{suffix:04d}",
        role=role,
        is_active=True,
        email_verified_at=datetime(2026, 8, 14, 8, 0, 0),
    )
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.flush()
    return user


def _car(*, suffix: int, model: str = "GLE 450 4MATIC") -> Car:
    car = Car(
        brand="Mercedes-Benz",
        model=model,
        year=2021,
        vin=f"W1NAUTHSURF{suffix:06d}",
        current_mileage=45000 + suffix,
        vehicle_identity_source="manual",
    )
    db.session.add(car)
    db.session.flush()
    return car


def _own(*, owner: User, car: Car, suffix: int) -> CarOwnership:
    ownership = CarOwnership(
        user_id=owner.id,
        car_id=car.id,
        plate_number=f"AS-{suffix:03d}-LA",
        mileage_at_transfer=car.current_mileage,
        is_active=True,
    )
    db.session.add(ownership)
    db.session.flush()
    return ownership


def _assign(*, driver: User, car: Car) -> CarDriver:
    assignment = CarDriver(
        user_id=driver.id,
        car_id=car.id,
        is_active=True,
    )
    db.session.add(assignment)
    db.session.flush()
    return assignment


def _csrf_token(client) -> str:
    client.get("/auth/login")
    with client.session_transaction() as flask_session:
        token = flask_session.get("_csrf_token")
        if not token:
            token = "authority-surface-test-csrf-token"
            flask_session["_csrf_token"] = token
        return str(token)


def _sign_in(client, user: User) -> None:
    response = client.post(
        "/auth/login",
        data={
            "csrf_token": _csrf_token(client),
            "email": user.email,
            "password": PASSWORD,
        },
    )
    assert response.status_code == 302


def test_driver_dashboard_uses_active_assignment_not_owner_empty_state(app, client):
    with app.app_context():
        owner = _user(suffix=1)
        driver = _user(suffix=2, role="driver")
        car = _car(suffix=1)
        _own(owner=owner, car=car, suffix=1)
        _assign(driver=driver, car=car)
        db.session.commit()
        car_id = car.id
        _sign_in(client, driver)

    response = client.get("/dashboard/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)

    assert "Mercedes-Benz GLE 450 4MATIC 2021" in body
    assert "Assigned Driver" in body
    assert "Open Driver Vehicle View" in body
    assert "Add Your First Vehicle" not in body
    assert f"/driver/cars/{car_id}" in body

    with client.session_transaction() as flask_session:
        assert flask_session.get("active_vehicle_id") == car_id
        # A presentation default still must not silently bind Rina.
        assert flask_session.get("rina_active_car_id") is None


def test_owner_dashboard_retains_owner_vehicle_management(app, client):
    with app.app_context():
        owner = _user(suffix=3)
        car = _car(suffix=3, model="S 450")
        _own(owner=owner, car=car, suffix=3)
        db.session.commit()
        _sign_in(client, owner)

    response = client.get("/dashboard/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)

    assert "Owner" in body
    assert "Vehicle Management" in body
    assert "Add Another Vehicle" in body
    assert "Open Driver Vehicle View" not in body


def test_driver_profile_is_presented_as_assignment_not_ownership(app, client):
    with app.app_context():
        owner = _user(suffix=4)
        driver = _user(suffix=5, role="driver")
        car = _car(suffix=4)
        _own(owner=owner, car=car, suffix=4)
        _assign(driver=driver, car=car)
        db.session.commit()
        _sign_in(client, driver)

    response = client.get("/profile/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)

    assert "Assigned Driver" in body
    assert "Assigned vehicles" in body
    assert "Vehicle relationship" in body
    assert "Owned vehicles" not in body
    assert "Assigned drivers" not in body


def test_admin_profile_and_base_navigation_use_administrator_label():
    profile_source = _source("templates/profiles/profile.html")
    base_source = _source("templates/base.html")

    assert "profile_role_label = 'Administrator'" in profile_source
    assert "aura_role_label = 'Administrator'" in base_source
    assert "current_user.role == 'admin'" in profile_source
    assert "{{ client_type }}" not in profile_source


def test_rina_chat_visibly_distinguishes_all_supported_authorities():
    source = _source("templates/components/rina_chat.html")

    for authority, label in (
        ("driver", "Assigned Driver"),
        ("owner", "Vehicle Owner"),
        ("advisor", "Advisor"),
        ("administrator", "Administrator"),
    ):
        assert f'authority === "{authority}"' in source
        assert f'label: "{label}"' in source

    assert "Owner financial and approval authority are not available" in source
    assert "selectedAuthority !== \"owner\"" in source
    assert "data.context_label || data.label" in source
    assert "as ${presentation.label}." in source


def test_dashboard_selection_reauthorizes_owner_or_driver_scope():
    source = _source("dashboard/routes.py")

    assert "CarDriver.query.filter" in source
    assert "resolve_rina_authority" in source
    assert "AUTHORITY_OWNER" in source
    assert "AUTHORITY_DRIVER" in source
    assert "Select professional vehicle scope from the advisor workflow." in source

def test_rina_chat_renders_assistant_markdown_without_raw_html():
    source = _source("templates/components/rina_chat.html")

    assert "function renderAssistantMarkdown" in source
    assert "function appendInlineMarkdown" in source
    assert 'role === "assistant"' in source
    assert 'document.createElement("ol")' not in source  # list type stays data-driven
    assert 'document.createElement(type)' in source
    assert "document.createTextNode" in source
    assert "strong.textContent = match[1]" in source
    assert "body.textContent = String(text || \"\")" in source
    assert "innerHTML" not in source
    assert "/^(#{1,4})\\s+(.+)$/" in source
    assert "/^(\\d+)\\.\\s+(.+)$/" in source

def test_rina_chat_prefers_female_voice_and_exposes_historical_copilot():
    source = _source("templates/components/rina_chat.html")

    assert 'id="rina-historical-copilot"' in source
    assert 'id="rina-historical-copilot-panel"' in source
    assert "/chat/historical-copilot?car_id=" in source
    assert "Rina can prepare missing historical memory" in source
    assert "Apply approved history" in source
    assert "Rina cannot undo or self-approve this action." in source
    assert "function chooseRinaVoice" in source
    assert '"Serena"' in source
    assert '"Samantha"' in source
    assert '"Microsoft Sonia Online"' in source
    assert "speech.voice = rinaVoice" in source
    assert "voiceschanged" in source
    assert "/chat/historical-copilot/rebuild" in source
    assert "Run full historical reconstruction" in source
    assert "Rebuild full historical intelligence" in source
    assert "Source coverage" in source
    assert "Historical reconstruction" in source
    assert "missing_from_durable_history" in source
    assert "Additional / uncertain vehicle identities" in source
    assert "Genuinely missing episodes" in source
    assert "Episodes needing advisor review" in source
    assert "Episodes belonging to another vehicle" in source
    assert "Archived / superseded sources" in source
    assert "Retrying failed media" in source
    assert "Discovering vehicles and service episodes" in source
    assert "Comparing reconstructed episodes with Aura history" in source
    assert "The latest rebuild failed during" in source
    assert "last successful snapshot" in source
    assert "Retry historical reasoning" in source



def test_professional_dashboard_dock_and_controls_preserve_admin_authority(app, client):
    with app.app_context():
        admin = _user(suffix=91, role="admin")
        db.session.commit()
        _sign_in(client, admin)
    response = client.get("/admin/dashboard")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'aura-professional-cockpit' in body
    assert 'aura-signature-professional.css' in body
    assert 'aria-label="Professional quick navigation"' in body
    assert 'aura-professional-command' in body
    assert 'aura-command-pulse' in body
    assert body.count("Signed in successfully.") == 1
    for label in ("Clients", "Alert Center", "Advisor Panel", "Priority Requests",
                  "Fleet Health", "Concerns", "Billing &amp; Accounts", "Add Client",
                  "Client View", "Treatment Actions", "Private Access Requests", "Sign Out"):
        assert label in body
    assert 'name="q"' in body
    assert 'aria-current="page"' in body
    assert client.get("/admin/clients").status_code == 200


def test_professional_advisor_nav_does_not_expose_admin_routes(app, client):
    with app.app_context():
        advisor = _user(suffix=92, role="advisor")
        db.session.commit()
        _sign_in(client, advisor)
    response = client.get("/dashboard/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'aura-professional-cockpit' in body
    dock = body.split('aria-label="Professional quick navigation"', 1)[1].split("</nav>", 1)[0]
    assert "/admin/" not in dock
    assert "Security" in dock and "Profile" in dock and "Rina" in dock
    assert client.get("/admin/clients").status_code == 403


def test_owner_navigation_remains_separate_from_professional_workspace(app, client):
    with app.app_context():
        owner = _user(suffix=93)
        db.session.commit()
        _sign_in(client, owner)
    response = client.get("/dashboard/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'aura-client-cockpit' in body
    assert 'aria-label="Quick navigation"' in body
    assert 'aria-label="Professional quick navigation"' not in body
    assert client.get("/admin/clients").status_code == 403
