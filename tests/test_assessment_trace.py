"""F12: scoped, frozen, explainable assessment evidence without raw identifiers."""
from datetime import datetime, timedelta
import json

import pytest

from evidence.review import link_evidence_to_reported_concern, review_evidence
from evidence.retrieval import EvidenceRetrievalAccessError, create_retrieval_grant
from extensions import db
from models import CarFault, CarOwnership, VehicleHealthSnapshot
from services.assessment_trace import historical_projections
from services.evidence_timeline import get_client_safe_evidence_timeline
from services.rina_context_resolver import resolve_rina_vehicle_context
from services.rina_memory_service import RinaMemoryBundle
from services.rina_provider_context import _trusted_context_payload
from services.vehicle_intelligence import calculate_vehicle_health
from test_authority_product_surfaces import _car, _own, _sign_in, _user
from test_evidence_conflicts import _assessment
from test_evidence_timeline import _evidence


def _records(trace, category):
    return [r for g in trace["groups"] for r in g["records"] if r["category"] == category]


def test_current_and_historical_trace_with_visibility_and_owner_permissions(app):
    owner = _user(suffix=121)
    advisor = _user(suffix=122, role="admin")
    outsider = _user(suffix=123)
    car = _car(suffix=121)
    ownership = _own(owner=owner, car=car, suffix=121)
    db.session.commit()
    empty = calculate_vehicle_health(car, ownership, include_trace=True)["assessment_trace"]
    assert any(g["key"] == "assessment_missing" and g["missing"] for g in empty["groups"])
    assert not _records(empty, "assessment")
    concern = CarFault(car_id=car.id, reported_by=owner.id, source="client", title="Private synthetic observation",
                       category="suspension & steering", description="Synthetic report", status="reported",
                       reported_at=datetime.utcnow())
    db.session.add(concern)
    db.session.flush()
    a = _assessment(car, ownership, advisor, datetime.utcnow(), "healthy")
    db.session.commit()

    linked = _evidence(car=car, uploader=owner, suffix=121)
    unlinked = _evidence(car=car, uploader=owner, suffix=122)
    private = _evidence(car=car, uploader=advisor, suffix=123, visibility="advisor")
    for row in (linked, unlinked, private):
        row.uploaded_at = datetime.utcnow()
        db.session.commit()
        review_evidence(reviewer_user_id=advisor.id, evidence_id=row.id,
                        decision="accepted", reason_code="advisor_verified")
        db.session.commit()
    link_evidence_to_reported_concern(reviewer_user_id=advisor.id, evidence_id=linked.id, concern_id=concern.id)
    db.session.commit()

    health = calculate_vehicle_health(car, ownership, include_trace=True)
    trace = health["assessment_trace"]
    assert health["health_status"] == "attention"
    assert _records(trace, "concern")
    assert _records(trace, "assessment")
    docs = _records(trace, "document")
    assert docs and all("not directly evaluated" in d["relevance"] for d in docs)
    assert len({d["record_anchor"] for d in docs}) == 1
    raw = json.dumps(trace)
    for forbidden in ("object_key", "evidence_id", "reviewed_by_user_id", "linked_to", "Private synthetic observation"):
        assert forbidden not in raw

    browser = app.test_client()
    with app.app_context():
        _sign_in(browser, owner)
        response = browser.get(f"/cars/{car.id}")
        assert response.status_code == 200
        assert b"Evidence behind this assessment" in response.data
        assert b"Accepted supporting evidence" in response.data
        assert b"View supporting evidence" in response.data
    admin = app.test_client()
    with app.app_context():
        _sign_in(admin, advisor)
        assert admin.get(f"/admin/cars/{car.id}").status_code == 200
        with admin.session_transaction() as session:
            csrf = session["_csrf_token"]
        result = admin.post(f"/admin/cars/{car.id}/health/review", data={
            "csrf_token": csrf, "health_status": "attention", "reason": "PRIVATE REVIEW RATIONALE",
            "review_due_at": (datetime.utcnow() + timedelta(days=2)).date().isoformat()})
        assert result.status_code in {302, 303}
    db.session.expire_all()
    snap = VehicleHealthSnapshot.query.filter_by(triggered_by="advisor_health_review").one()
    assert snap.evidence_context["assessment_trace_manifest"]["version"] == 1
    past = historical_projections(car, ownership)[0]["trace"]
    assert _records(past, "document")
    assert "PRIVATE REVIEW RATIONALE" not in json.dumps(past)
    assert all("Engine: Healthy" in r["finding"] for r in _records(past, "assessment"))
    _assessment(car, ownership, advisor, datetime.utcnow() + timedelta(seconds=1), "critical")
    db.session.commit()
    assert calculate_vehicle_health(car, ownership, include_trace=True)["health_status"] == "critical"
    assert historical_projections(car, ownership)[0]["trace"] == past
    linked.visibility = "advisor"
    db.session.commit()
    changed = historical_projections(car, ownership)[0]["trace"]
    assert not _records(changed, "document")
    assert changed["incomplete"]

    with app.app_context():
        history = browser.get(f"/health/cars/{car.id}/assessment-evidence/history")
        assert history.status_code == 200
        assert b"PRIVATE REVIEW RATIONALE" not in history.data
        assert b"Some supporting details cannot be reliably linked or disclosed" in history.data
    other = app.test_client()
    with app.app_context():
        _sign_in(other, outsider)
        assert other.get(f"/health/cars/{car.id}/assessment-evidence/history").status_code == 404
    context = resolve_rina_vehicle_context(user_id=owner.id, car_id=car.id)
    memory = RinaMemoryBundle(owner.id, car.id, context.authority, (), (), ())
    payload = _trusted_context_payload(context=context, memory=memory, message="Which evidence supports my status?")
    assert "assessment_trace" in payload["vehicle_health"]
    assert "PRIVATE REVIEW RATIONALE" not in json.dumps(payload)
    assert not _records(payload["vehicle_health"]["assessment_trace"], "document")
    assert a.id is not None


def test_transferred_vehicle_does_not_inherit_previous_owner_evidence(app):
    old = _user(suffix=124)
    new = _user(suffix=125)
    advisor = _user(suffix=126, role="admin")
    car = _car(suffix=124)
    prior = _own(owner=old, car=car, suffix=124)
    prior.start_date = datetime.utcnow() - timedelta(days=30)
    db.session.commit()
    row = _evidence(car=car, uploader=old, suffix=124)
    row.uploaded_at = datetime.utcnow() - timedelta(days=2)
    db.session.commit()
    review_evidence(reviewer_user_id=advisor.id, evidence_id=row.id,
                    decision="accepted", reason_code="advisor_verified")
    db.session.commit()
    prior.is_active = False
    prior.end_date = datetime.utcnow()
    db.session.commit()
    active = _own(owner=new, car=car, suffix=125)
    db.session.commit()
    assert not get_client_safe_evidence_timeline(car_id=car.id, viewer_user_id=new.id).records
    with pytest.raises(EvidenceRetrievalAccessError):
        create_retrieval_grant(user_id=new.id, evidence_id=row.id,
                               secret_key="synthetic-only", grant_seconds=60)
    assert not _records(calculate_vehicle_health(car, active, include_trace=True)["assessment_trace"], "document")


def test_repair_completion_and_private_outcome_do_not_create_false_reassurance(app):
    from models import Consultation, TreatmentPlan
    from treatment.models import TreatmentAction, TreatmentOutcome

    owner = _user(suffix=127)
    advisor = _user(suffix=128, role="admin")
    car = _car(suffix=127)
    ownership = _own(owner=owner, car=car, suffix=127)
    db.session.commit()
    assessment = _assessment(car, ownership, advisor, datetime.utcnow(), "healthy")
    db.session.flush()
    consultation = assessment.consultation
    assert isinstance(consultation, Consultation)
    plan = TreatmentPlan(car_id=car.id, consultation_id=consultation.id,
                         advisor_id=advisor.id, title="Synthetic repair")
    db.session.add(plan)
    db.session.flush()
    completed = datetime.utcnow() - timedelta(minutes=10)
    action = TreatmentAction(car_id=car.id, treatment_plan_id=plan.id,
        created_by_user_id=advisor.id, creation_key="f12-action", title="Synthetic work",
        status="completed", completed_at=completed, visibility="client")
    db.session.add(action)
    db.session.commit()

    health = calculate_vehicle_health(car, ownership, include_trace=True)
    trace = health["assessment_trace"]
    assert health["health_status"] == "attention"
    repair = next(g for g in trace["groups"] if g["key"] == "repair")
    assert any(r["category"] == "repair" and "not proof of resolution" in r["verification"] for r in repair["records"])
    assert not _records(trace, "outcome")
    db.session.add(TreatmentOutcome(car_id=car.id, treatment_plan_id=plan.id, treatment_action_id=action.id,
        recorded_by_user_id=advisor.id, recording_key="f12-private-outcome", progression_direction="deteriorating",
        summary="PRIVATE OUTCOME CONTENT", visibility="advisor", provenance_kind="professional_observation",
        provenance_data={"method": "synthetic"}, observed_at=datetime.utcnow()))
    db.session.commit()
    trace = calculate_vehicle_health(car, ownership, include_trace=True)["assessment_trace"]
    repair = next(g for g in trace["groups"] if g["key"] == "repair")
    assert repair["incomplete"]
    assert not _records(trace, "outcome")
    assert "PRIVATE OUTCOME CONTENT" not in json.dumps(trace)

    old = VehicleHealthSnapshot(car_id=car.id, ownership_id=ownership.id, health_score=60,
        health_status="attention", triggered_by="advisor_health_review", reviewed_by_user_id=advisor.id,
        created_at=datetime.utcnow() - timedelta(days=10), review_due_at=datetime.utcnow()-timedelta(days=2),
        reasons=["Legacy"], evidence_context={"refs": {}})
    db.session.add(old)
    db.session.commit()
    history = historical_projections(car, ownership)
    assert history[0]["trace"]["legacy"]
    assert not history[0]["trace"]["groups"]
    assert calculate_vehicle_health(car, ownership, include_trace=True)["evidence_freshness"] == "review_required"


def test_legacy_snapshot_uses_only_frozen_assessment_and_no_later_records(app):
    owner = _user(suffix=129)
    advisor = _user(suffix=130, role="admin")
    car = _car(suffix=129)
    ownership = _own(owner=owner, car=car, suffix=129)
    db.session.commit()
    assessment = _assessment(car, ownership, advisor, datetime.utcnow() - timedelta(minutes=2), "healthy")
    db.session.commit()
    candidate = calculate_vehicle_health(car, ownership, for_review=True)
    snap = VehicleHealthSnapshot(car_id=car.id, ownership_id=ownership.id, health_score=80,
        health_status="attention", triggered_by="advisor_health_review", reviewed_by_user_id=advisor.id,
        evidence_context=candidate["evidence_context"], created_at=datetime.utcnow())
    db.session.add(snap)
    db.session.commit()
    _assessment(car, ownership, advisor, datetime.utcnow(), "critical")
    db.session.commit()
    trace = historical_projections(car, ownership)[0]["trace"]
    assert trace["legacy"] and trace["incomplete"]
    assert len(_records(trace, "assessment")) == 1
    assert "Engine: Healthy" in _records(trace, "assessment")[0]["finding"]
    assert "Engine: Critical" not in json.dumps(trace)
    assert not _records(trace, "document")
    assert assessment.id is not None
