"""F12: assessment-specific owner disclosure and frozen review regression."""
import json
from datetime import datetime, timedelta

from evidence.review import link_evidence_to_reported_concern, review_evidence
from extensions import db
from models import CarFault, CarOwnership, VehicleHealthSnapshot
from services.rina_context_resolver import resolve_rina_vehicle_context
from services.rina_memory_service import RinaMemoryBundle
from services.rina_provider_context import _trusted_context_payload
from services.vehicle_intelligence import calculate_vehicle_health
from test_authority_product_surfaces import _car, _own, _sign_in, _user
from test_evidence_conflicts import _assessment
from test_evidence_timeline import _evidence


def test_empty_trace_preserves_unknowns(app):
    owner = _user(suffix=1201)
    car = _car(suffix=1201)
    ownership = _own(owner=owner, car=car, suffix=1201)
    db.session.commit()
    health = calculate_vehicle_health(car, ownership, include_trace=True)
    trace = health["assessment_evidence"]
    assert health["health_status"] == "attention"
    assert not trace["records"]
    assert trace["assessment_finalized_at"] is None
    assert any(r["code"] == "assessment_missing" and r["limited"] for r in trace["reasons"])


def test_exact_links_frozen_review_and_restriction(app):
    owner = _user(suffix=1202)
    advisor = _user(suffix=1203, role="admin")
    outsider = _user(suffix=1204)
    car = _car(suffix=1202)
    ownership = _own(owner=owner, car=car, suffix=1202)
    db.session.commit()
    now = datetime.utcnow()
    concern = CarFault(car_id=car.id, reported_by=owner.id, title="Synthetic steering concern",
                       description="Intermittent steering resistance", category="suspension & steering",
                       source="client", status="reported", reported_at=now)
    db.session.add(concern)
    db.session.commit()
    _assessment(car, ownership, advisor, now, "monitoring")
    db.session.commit()
    linked = _evidence(car=car, uploader=owner, suffix=1202)
    unlinked = _evidence(car=car, uploader=owner, suffix=1203)
    restricted = _evidence(car=car, uploader=advisor, suffix=1204, visibility="advisor")
    for row in (linked, unlinked, restricted):
        review_evidence(reviewer_user_id=advisor.id, evidence_id=row.id,
                        decision="accepted", reason_code="advisor_verified")
    link_evidence_to_reported_concern(reviewer_user_id=advisor.id, evidence_id=linked.id,
                                     concern_id=concern.id)
    db.session.commit()
    health = calculate_vehicle_health(car, ownership, include_trace=True, trace_documents=True)
    trace = health["assessment_evidence"]
    assert health["health_status"] == "attention"
    assert sum(r["category"] == "accepted_evidence" for r in trace["records"]) == 1
    assert any(r["record_title"] == concern.title for r in trace["records"])
    assert any(r["category"] == "professional_assessment" for r in trace["records"])
    for reason in trace["reasons"]:
        assert set(reason["records"]) <= {r["number"] for r in trace["records"]}
    serialized = json.dumps(trace)
    for value in (linked.object_key, unlinked.object_key, restricted.object_key, "evidence_id", "ownership_id"):
        assert value not in serialized
    assert not any(r["category"] == "accepted_evidence" for r in
                   calculate_vehicle_health(car, ownership, include_trace=True)["assessment_evidence"]["records"])

    candidate = calculate_vehicle_health(car, ownership, for_review=True)
    snapshot = VehicleHealthSnapshot(car_id=car.id, ownership_id=ownership.id,
        health_status="attention", health_score=candidate["health_score"], triggered_by="advisor_health_review",
        reviewed_by_user_id=advisor.id, review_due_at=now + timedelta(days=2),
        evidence_context=candidate["evidence_context"], reasons=candidate["risk_reasons"])
    db.session.add(snapshot)
    db.session.commit()
    before = calculate_vehicle_health(car, ownership, include_trace=True, include_history=True,
                                      trace_documents=True)["assessment_evidence_history"][0]["trace"]
    assert any(r["category"] == "accepted_evidence" for r in before["records"])
    linked.visibility = "advisor"
    concern.description = "Newer observation not part of the original review"
    db.session.commit()
    current = calculate_vehicle_health(car, ownership, include_trace=True, include_history=True,
                                       trace_documents=True)
    historic = current["assessment_evidence_history"][0]["trace"]
    assert historic["limited"]
    assert not any(r["category"] == "accepted_evidence" for r in historic["records"])
    assert "Newer observation" not in json.dumps(historic)
    assert "Intermittent steering resistance" not in json.dumps(historic)

    context = resolve_rina_vehicle_context(user_id=owner.id, car_id=car.id)
    memory = RinaMemoryBundle(owner.id, car.id, context.authority, (), (), ())
    payload = _trusted_context_payload(context=context, memory=memory, message="What evidence supports my status?")
    assert payload["vehicle_health"]["assessment_evidence"]["records"]
    assert not any(r["category"] == "accepted_evidence" for r in
                   payload["vehicle_health"]["assessment_evidence"]["records"])
    browser = app.test_client()
    with app.app_context():
        _sign_in(browser, outsider)
        assert browser.get(f"/cars/{car.id}/health").status_code == 404
    browser = app.test_client()
    with app.app_context():
        _sign_in(browser, owner)
        response = browser.get(f"/cars/{car.id}")
        assert response.status_code == 200
        assert b"Reasons and their supporting records" in response.data
        assert b"Evidence informing this assessment" in response.data


def test_previous_ownership_is_not_attributed_to_current_owner(app):
    former = _user(suffix=1205)
    owner = _user(suffix=1206)
    advisor = _user(suffix=1207, role="admin")
    car = _car(suffix=1205)
    old = _own(owner=former, car=car, suffix=1205)
    db.session.commit()
    _assessment(car, old, advisor, datetime.utcnow(), "critical")
    old.is_active = False
    old.end_date = datetime.utcnow()
    db.session.add(CarFault(car_id=car.id, reported_by=former.id, title="Previous owner confidential concern",
                           description="Previous owner confidential description", category="observation",
                           source="client", status="reported", reported_at=datetime.utcnow()))
    db.session.flush()
    ownership = CarOwnership(car_id=car.id, user_id=owner.id, is_active=True,
                             plate_number="F12-QA-TRANSFER", mileage_at_transfer=car.current_mileage)
    db.session.add(ownership)
    db.session.commit()
    trace = calculate_vehicle_health(car, ownership, include_trace=True)["assessment_evidence"]
    assert "Previous owner confidential" not in json.dumps(trace)
    assert not any(r["category"] == "professional_assessment" for r in trace["records"])
    assert any(r["code"] == "concerns" and r["limited"] for r in trace["reasons"])
