"""Run the real assessment handlers against disposable fictional data only."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def require_sandbox() -> None:
    if (
        os.environ.get("APP_ENV") != "testing"
        or os.environ.get("SQLALCHEMY_DATABASE_URI") != "sqlite:///:memory:"
        or os.environ.get("AURA_ISOLATED_ASSESSMENT_SMOKE") != "1"
        or any(os.environ.get(k) for k in ("RAILWAY_ENVIRONMENT_NAME", "DATABASE_URL", "DATABASE_PRIVATE_URL"))
    ):
        raise SystemExit("Refusing assessment smoke outside its disposable sandbox.")


def main() -> None:
    require_sandbox()
    from PIL import Image
    from app import app
    from evidence.storage import RetrievedEvidenceObject, StoredEvidenceObject
    from extensions import db
    from models import Car, CarOwnership, Consultation, User, VehicleAssessment
    from models_professional_assessment import AssessmentFinding

    if app.config["SQLALCHEMY_DATABASE_URI"] != "sqlite:///:memory:":
        raise SystemExit("Refusing to create fixtures in a non-disposable DB.")

    class PrivateMemoryStorage:
        provider_name = "r2"

        def __init__(self) -> None:
            self.objects: dict[str, bytes] = {}

        def put_bytes(self, *, object_key, payload, content_type):
            self.objects[object_key] = payload
            return StoredEvidenceObject(self.provider_name, object_key, len(payload))

        def get_bytes(self, *, object_key, max_bytes):
            payload = self.objects[object_key]
            if len(payload) > max_bytes:
                raise RuntimeError("Synthetic object exceeded the retrieval limit.")
            return RetrievedEvidenceObject(self.provider_name, object_key, payload, len(payload))

    app.config.update(
        TESTING=True,
        EVIDENCE_IMAGE_INTAKE_ENABLED=True,
        EVIDENCE_RETRIEVAL_ENABLED=True,
        EVIDENCE_RETENTION_DAYS="1",
        EVIDENCE_RETRIEVAL_GRANT_SECONDS="60",
    )
    app.extensions["evidence_storage_provider"] = PrivateMemoryStorage()
    password = token_urlsafe(30)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with app.app_context():
        db.create_all()
        users = []
        for index, role in enumerate(("admin", "user", "user"), start=1):
            user = User(name=f"Fictional QA {index}", email=f"aura-qa-{index}@example.invalid",
                        phone_number=f"+1555010000{index}", role=role, is_active=True, email_verified_at=now)
            user.set_password(password)
            db.session.add(user)
            users.append(user)
        db.session.flush()
        advisor, owner, other = users
        emails = [user.email for user in users]
        car = Car(brand="Fictional", model="QA-001", year=2021, vin="W1NAURATEST000001", current_mileage=64000)
        db.session.add(car)
        db.session.flush()
        ownership = CarOwnership(user_id=owner.id, car_id=car.id, plate_number="QA-001",
                                 mileage_at_transfer=64000, is_active=True)
        db.session.add(ownership)
        db.session.flush()
        consultation = Consultation(car_id=car.id, ownership_id=ownership.id, advisor_id=advisor.id,
                                    client_id=owner.id, status="in_progress", scheduled_for=now, started_at=now)
        db.session.add(consultation)
        db.session.flush()
        assessment = VehicleAssessment(consultation_id=consultation.id, car_id=car.id, advisor_id=advisor.id,
                                       status="draft", is_finalized=False, vin=car.vin, mileage_at_assessment=64000)
        db.session.add(assessment)
        db.session.flush()
        car_id, assessment_id = car.id, assessment.id
        db.session.commit()

    def csrf(client):
        with client.session_transaction() as session:
            return session["_csrf_token"]

    def login(email):
        client = app.test_client()
        client.get("/auth/login")
        response = client.post("/auth/login", data={"email": email, "password": password, "csrf_token": csrf(client)})
        if response.status_code not in {302, 303}:
            raise RuntimeError("Fictional staging smoke login failed.")
        client.get("/")
        return client

    def expect(response, code, *markers):
        if response.status_code != code or any(marker not in response.data for marker in markers):
            raise RuntimeError(f"Synthetic assessment route did not meet expectations: {response.status_code} expected {code}.")

    advisor_client, owner_client, stranger_client = map(login, emails)
    staff = f"/admin/assessments/{assessment_id}"
    reports = f"/cars/{car_id}/assessment-reports"
    owner_link = f"/assessments/{assessment_id}/client-view"
    expect(advisor_client.get("/admin/consultations"), 200, b"Continue saved assessment")
    expect(advisor_client.get(staff + "/edit"), 200, b"Assessment actions", b"Client report")
    expect(owner_client.get(reports), 200, b"No reports available yet")
    expect(stranger_client.get(reports), 404)
    buffered = BytesIO()
    Image.new("RGB", (80, 64), "navy").save(buffered, format="JPEG")
    buffered.seek(0)
    upload = advisor_client.post(staff + "/capture", data={
        "image": (buffered, "synthetic-qa.jpg"), "source": "library",
        "consent_confirmed": "true", "csrf_token": csrf(advisor_client)})
    expect(upload, 201)
    evidence_id = str(upload.json["id"])
    finding = b"Synthetic QA steering observation"
    expect(advisor_client.post(staff + "/findings", data={
        "system": "suspension_status", "classification": "verified", "evidence_kind": "observation",
        "statement": finding.decode(), "evidence_id": evidence_id, "csrf_token": csrf(advisor_client)}), 302)
    expect(advisor_client.get(staff + "/findings"), 200, finding, b"Download image")
    grant = advisor_client.post(f"/evidence/{evidence_id}/grant", headers={"X-CSRF-Token": csrf(advisor_client)})
    expect(grant, 201)
    retrieved = advisor_client.post(grant.json["content_endpoint"], data={"grant_token": grant.json["grant_token"]},
                                    headers={"X-CSRF-Token": csrf(advisor_client)})
    expect(retrieved, 200)
    if retrieved.mimetype != "image/jpeg" or not retrieved.data:
        raise RuntimeError("Synthetic media retrieval did not return an image.")
    expect(advisor_client.post(staff + "/share", data={"action": "enable", "csrf_token": csrf(advisor_client)}), 303)
    expect(owner_client.get(reports), 200, b"Preliminary assessment")
    private_view = owner_client.get(owner_link)
    expect(private_view, 200, b"Preliminary assessment")
    if finding in private_view.data:
        raise RuntimeError("A private finding was exposed in the owner report.")
    expect(stranger_client.get(owner_link), 404)
    with app.app_context():
        finding_id = AssessmentFinding.query.filter_by(assessment_id=assessment_id).one().id
    expect(advisor_client.post(staff + "/findings", data={
        "target_finding_id": str(finding_id), "disclosure_confirmed": "yes", "evidence_id": evidence_id,
        f"release_{evidence_id}": "yes", "csrf_token": csrf(advisor_client)}), 302)
    expect(owner_client.get(owner_link), 200, finding)
    print("Isolated assessment smoke passed: advisor navigation, photo save/reopen/retrieve, owner report and access boundaries.")


if __name__ == "__main__":
    main()
