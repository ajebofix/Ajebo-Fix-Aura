"""Idempotent synthetic login fixtures for Aura's *isolated* Signature staging project.

This module is exclusive to the QA branch. It must never be imported by app
startup or run in any environment other than the hard-pinned staging project.
Credentials are read from Railway environment variables, never from source.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


STAGING_PROJECT_ID = "4acf602f-11e1-4da5-99e5-d0483ae56374"
STAGING_ENVIRONMENT_ID = "2a158e6f-e984-4092-8e4f-046a403c5752"

ACCOUNTS = (
    ("admin", "admin", "Aura Test Administrator", "staging.admin@example.com", "08000001111"),
    ("owner", "user", "Aura Test Vehicle Owner", "staging.owner@example.com", "08000001112"),
    ("driver", "driver", "Aura Test Driver", "staging.driver@example.com", "08000001113"),
    ("advisor", "advisor", "Aura Test Advisor", "staging.advisor@example.com", "08000001114"),
)


def _require_isolated_staging() -> None:
    guards = {
        "APP_ENV": "staging",
        "RAILWAY_PROJECT_ID": STAGING_PROJECT_ID,
        "RAILWAY_ENVIRONMENT_ID": STAGING_ENVIRONMENT_ID,
        "STAGING_SYNTHETIC_FIXTURES_ENABLED": "true",
    }
    mismatches = [
        key for key, expected in guards.items()
        if os.environ.get(key) != expected
    ]
    if mismatches:
        raise RuntimeError(
            "Synthetic fixture creation refused: wrong staging scope: "
            + ", ".join(mismatches)
        )

    for role, _, _, _, _ in ACCOUNTS:
        value = os.environ.get(f"STAGING_{role.upper()}_PASSWORD", "")
        if len(value) < 20:
            raise RuntimeError(
                f"Missing or too-short STAGING_{role.upper()}_PASSWORD"
            )


def main() -> None:
    _require_isolated_staging()

    from app import create_app
    from extensions import db
    from models import Car, CarDriver, CarOwnership, Consultation, User, VehicleAssessment

    app = create_app()
    with app.app_context():
        if db.engine.url.get_backend_name() != "postgresql":
            raise RuntimeError("Synthetic QA requires dedicated PostgreSQL")

        users = {}
        for role, database_role, name, email, phone in ACCOUNTS:
            account = User.query.filter_by(email=email).one_or_none()
            if account is None:
                account = User(
                    name=name, email=email, phone_number=phone,
                    role=database_role, is_active=True,
                )
                db.session.add(account)
            account.name = name
            account.phone_number = phone
            account.role = database_role
            account.is_active = True
            account.email_verified_at = datetime.utcnow()
            account.set_password(
                os.environ[f"STAGING_{role.upper()}_PASSWORD"]
            )
            db.session.flush()
            users[role] = account

        # Clearly fictional example vehicles: only synthetic facts and owner
        # authority are stored; no claims about diagnostics, repairs or billing.
        sample_vehicles = (
            ("AURASTAGE00000001", "S 450", 2021, 46000, "QA-001-LA"),
            ("AURASTAGE00000002", "GLE 450 4MATIC", 2022, 28000, "QA-002-LA"),
            ("AURASTAGEF0500001", "GLK 350", 2013, 127000, "QA-F05-LA"),
        )
        vehicles = []
        for vin, model, year, mileage, plate in sample_vehicles:
            car = Car.query.filter_by(vin=vin).one_or_none()
            if car is None:
                car = Car(
                    brand="Mercedes-Benz", model=model, year=year,
                    vin=vin, current_mileage=mileage,
                    vehicle_identity_source="manual",
                )
                db.session.add(car)
                db.session.flush()

            relationship = CarOwnership.query.filter_by(
                user_id=users["owner"].id, car_id=car.id,
            ).one_or_none()
            if relationship is None:
                db.session.add(CarOwnership(
                    user_id=users["owner"].id,
                    car_id=car.id,
                    plate_number=plate,
                    mileage_at_transfer=mileage,
                    is_active=True,
                ))
            vehicles.append(car)

        # AV-BIP-F05 fictional demonstration. Only this dedicated synthetic
        # VIN is seeded; do not touch unrelated or production vehicles.
        demo = vehicles[2]
        db.session.flush()
        stewardship = CarOwnership.query.filter_by(
            car_id=demo.id, user_id=users["owner"].id, is_active=True,
        ).one()
        for when, finding in (
            (datetime(2026, 11, 24, 10), "critical"),
            (datetime(2026, 11, 28, 14), "healthy"),
        ):
            consultation = Consultation.query.filter_by(
                car_id=demo.id, ownership_id=stewardship.id, scheduled_for=when,
            ).one_or_none()
            if consultation is None:
                consultation = Consultation(
                    car_id=demo.id, ownership_id=stewardship.id,
                    advisor_id=users["admin"].id, client_id=users["owner"].id,
                    status="completed", scheduled_for=when,
                )
                db.session.add(consultation)
                db.session.flush()
            assessment = VehicleAssessment.query.filter_by(
                consultation_id=consultation.id,
            ).one_or_none()
            if assessment is None:
                db.session.add(VehicleAssessment(
                    car_id=demo.id, consultation_id=consultation.id,
                    advisor_id=users["admin"].id, finalized_by=users["admin"].id,
                    status="finalized", is_finalized=True, finalized_at=when,
                    vin=demo.vin, mileage_at_assessment=demo.current_mileage,
                    engine_status=finding, transmission_status="healthy",
                    suspension_status="healthy", electrical_status="healthy",
                    cooling_status="healthy",
                ))
        db.session.flush()
        from services.evidence_conflicts import conflict_projection
        from services.vehicle_intelligence import calculate_vehicle_health
        demo_cases, _, _ = conflict_projection(demo, stewardship)
        if not any(case["kind"] == "critical_change_review" for case in demo_cases):
            raise RuntimeError("Synthetic F05 candidate was not detected")
        demo_health = calculate_vehicle_health(demo, stewardship)
        print("F05 synthetic demonstration vehicle ID:", demo.id,
              "health status:", demo_health["health_status"],
              "reconciliation required:", demo_health["evidence_reconciliation_required"])

        driver_link = CarDriver.query.filter_by(
            user_id=users["driver"].id, car_id=vehicles[0].id,
        ).one_or_none()
        if driver_link is None:
            db.session.add(CarDriver(
                user_id=users["driver"].id,
                car_id=vehicles[0].id,
                is_active=True,
            ))

        db.session.commit()
        print(
            "Synthetic Aura staging fixtures verified: "
            "4 role-specific accounts, 3 fictitious vehicles including F05; "
            "no production account/data access."
        )


if __name__ == "__main__":
    main()
