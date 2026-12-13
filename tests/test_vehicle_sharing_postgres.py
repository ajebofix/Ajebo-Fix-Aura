"""F13 concurrency against a disposable, Alembic-migrated PostgreSQL database."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from flask import url_for
from sqlalchemy import text

from app import create_app
from extensions import db
from models import CarOwnership, EventAuditLog, VehicleEvent
from sharing.models import VehicleShareAudit, VehicleShareGrant
from services import vehicle_sharing_service as sharing
from test_authority_product_surfaces import _car, _own, _sign_in, _user, PASSWORD


@pytest.fixture
def pg_app():
    if os.getenv("AURA_F13_POSTGRES_CI") != "1":
        pytest.skip("Requires dedicated migrated F13 PostgreSQL CI database")
    app = create_app()
    app.config.update(TESTING=True, VEHICLE_RECORD_SHARING_ENABLED=True)
    with app.app_context():
        assert db.engine.dialect.name == "postgresql"
        assert db.session.execute(text("SELECT current_database()")).scalar() == "aura_f13_ci"
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        config = Config("migrations/alembic.ini")
        config.set_main_option("script_location", "migrations")
        assert set(db.session.execute(text("SELECT version_num FROM alembic_version")).scalars()) == set(ScriptDirectory.from_config(config).get_heads())
        db.session.rollback()
    return app


def test_concurrent_confirm_redeem_and_transfer(pg_app, monkeypatch):
    app = pg_app
    with app.app_context():
        owner, recipient, new_owner = (_user(suffix=n) for n in (931, 932, 933))
        car = _car(suffix=931)
        ownership = _own(owner=owner, car=car, suffix=931)
        db.session.commit()
        owner_id, recipient_id, new_owner_id = owner.id, recipient.id, new_owner.id
        car_id, ownership_id = car.id, ownership.id
        preview = sharing.preview_share(actor_id=owner_id, car_id=car_id,
            recipient_code=sharing.enroll_recipient(actor_id=recipient_id, password=PASSWORD), purpose="buyer", hours=24)
        browser = app.test_client()
        _sign_in(browser, owner)
        with app.test_request_context():
            path = url_for("stewardship.request_stewardship_transfer", car_id=car_id)

    def race(operation):
        gate = Barrier(2)
        def worker():
            with app.app_context():
                gate.wait(timeout=10)
                try:
                    return operation()
                except sharing.ShareUnavailable:
                    return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            return [f.result(timeout=20) for f in futures]

    results = race(lambda: sharing.confirm_share(actor_id=owner_id, confirmation=preview["confirmation"]))
    grants = [g for g in results if g is not None]
    assert len(grants) == 1
    grant = grants[0]
    results = race(lambda: sharing.redeem_share(actor_id=recipient_id, secret=grant["secret"]))
    assert results.count(grant["reference"]) == 1 and results.count(None) == 1

    with app.app_context():
        assert VehicleShareGrant.query.count() == 1
        assert VehicleShareAudit.query.filter_by(action="created").count() == 1
        assert VehicleShareAudit.query.filter_by(action="redeemed").count() == 1
        assert sharing.read_share(actor_id=recipient_id, reference=grant["reference"])["reference"] == grant["reference"]

    # Transfer pauses after its canonical vehicle row lock has been acquired.
    # The recipient reader must wait and then see the committed invalidation.
    transfer_locked, release_transfer, read_attempt = Event(), Event(), Event()
    original = sharing.invalidate_vehicle_shares_on_transfer

    def pause_transfer(**kwargs):
        transfer_locked.set()
        assert release_transfer.wait(timeout=15)
        original(**kwargs)

    monkeypatch.setattr("ownership.routes.invalidate_vehicle_shares_on_transfer", pause_transfer)
    monkeypatch.setattr("ownership.routes.trigger_vehicle_intelligence", lambda **kwargs: None)
    monkeypatch.setattr("ownership.routes.create_health_snapshot", lambda **kwargs: None)

    def transfer():
        browser.get("/auth/login")
        with browser.session_transaction() as session:
            csrf = session["_csrf_token"]
        response = browser.post(path, json={"new_client_id": new_owner_id, "mileage": 47000,
            "plate_number": "AS-933-LA", "password": PASSWORD, "confirm_transfer": True},
            headers={"X-CSRF-Token": csrf})
        return response.status_code

    def read():
        with app.app_context():
            read_attempt.set()
            try:
                sharing.read_share(actor_id=recipient_id, reference=grant["reference"])
                return "disclosed"
            except sharing.ShareUnavailable:
                return "denied"

    with ThreadPoolExecutor(max_workers=2) as pool:
        transfer_future = pool.submit(transfer)
        try:
            assert transfer_locked.wait(timeout=10)
            read_future = pool.submit(read)
            assert read_attempt.wait(timeout=10)
            # Confirm PostgreSQL actually sees a lock wait, not merely a delayed thread.
            with app.app_context():
                import time
                deadline = time.monotonic() + 8
                blocked = False
                while time.monotonic() < deadline:
                    blocked = db.session.execute(text(
                        "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                        "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                        "AND cardinality(pg_blocking_pids(pid)) > 0)"
                    )).scalar()
                    db.session.rollback()
                    if blocked:
                        break
                    time.sleep(0.05)
                assert blocked, "Expected a real PostgreSQL lock wait"
            assert not read_future.done()
        finally:
            release_transfer.set()
        assert transfer_future.result(timeout=20) == 200
        assert read_future.result(timeout=20) == "denied"

    with app.app_context():
        row = VehicleShareGrant.query.one()
        assert row.invalidation_reason == "invalidated"
        assert not db.session.get(CarOwnership, ownership_id).is_active
        assert CarOwnership.query.filter_by(car_id=car_id, is_active=True, user_id=new_owner_id).count() == 1
        event = VehicleEvent.query.filter_by(car_id=car_id, event_type="stewardship.transferred").one()
        assert event.visibility == "internal"
        assert EventAuditLog.query.filter_by(event_id=event.id).count() == 1
        assert VehicleShareAudit.query.filter_by(grant_id=row.id, action="invalidated").count() == 1
        assert VehicleShareAudit.query.filter_by(grant_id=row.id, action="accessed").count() == 1
