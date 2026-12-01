"""F08: observation decisions are evidence-bound, scoped and not time-based clearance."""
from datetime import datetime, timedelta
import json

import pytest

from evidence.review import link_evidence_to_reported_concern, review_evidence
from extensions import db
from health.observation_models import ObservationDecision
from models import CarFault
from services.observation_protocol import ObservationError, protocol_projection, record_observation
from services.rina_context_resolver import resolve_rina_vehicle_context
from services.rina_memory_service import RinaMemoryBundle
from services.rina_provider_context import _instructions, _trusted_context_payload
from services.vehicle_intelligence import calculate_vehicle_health
from test_authority_product_surfaces import _car, _own, _sign_in, _user
from test_evidence_conflicts import _assessment
from test_evidence_timeline import _evidence


REASON = "Synthetic advisor rationale for concern-specific verification."


def _fixture():
    owner = _user(suffix=991)
    advisor = _user(suffix=992, role="admin")
    outsider = _user(suffix=993)
    car = _car(suffix=991)
    ownership = _own(owner=owner, car=car, suffix=991)
    concern = CarFault(car_id=car.id, reported_by=owner.id, title="Synthetic intermittent concern",
                       category="observation", description="Synthetic intermittent symptom.",
                       status="reported", source="client", reported_at=datetime.utcnow())
    db.session.add(concern)
    db.session.commit()
    return owner, advisor, outsider, car, ownership, concern


def _plan():
    return {"baseline": "Synthetic intermittent symptom in defined conditions.",
            "conditions": "Professionally approved normal operating conditions.",
            "method": "Document actual operating conditions and repeat verification.",
            "escalation": "Stop routine monitoring and seek review if symptom recurs.",
            "minimum_hours": "0", "minimum_km": "10", "baseline_km": "45000",
            "review_due_at": (datetime.utcnow() + timedelta(days=2)).isoformat(),
            "technical_basis": "Synthetic protocol distance selected for this test only.",
            "rationale": REASON}


def test_observation_exit_requires_operating_evidence_and_separate_approval(app):
    owner, advisor, outsider, car, ownership, concern = _fixture()

    def submit(actor, version, state, fields):
        return record_observation(car_id=car.id, concern_id=concern.id,
                                  actor_user_id=actor.id, expected_version=version,
                                  state=state, fields=fields)

    before = calculate_vehicle_health(car, ownership)
    requirements = {r["key"]: r["state"] for r in before["observation_readiness"]["requirements"]}
    assert requirements["maintenance"] == "context_gap"
    assert requirements["assessment"] == "outstanding"
    assert requirements["concerns"] == "outstanding"
    assert not before["observation_readiness"]["stable_supported"]

    with pytest.raises(PermissionError):
        submit(owner, 0, "planned", _plan())
    with pytest.raises(PermissionError):
        submit(outsider, 0, "planned", _plan())
    with pytest.raises(ObservationError):
        submit(advisor, 0, "planned", {**_plan(), "minimum_km": "0"})
    plan = submit(advisor, 0, "planned", _plan())
    db.session.commit()
    future = datetime.utcnow() + timedelta(days=3)
    projection = protocol_projection(car, ownership, now=future)[0][0]
    assert projection["review_due"]
    assert projection["state"] == "planned"
    assert calculate_vehicle_health(car, ownership)["health_status"] == "attention"

    evidence = _evidence(car=car, uploader=owner, suffix=991)
    evidence.captured_at = datetime.utcnow()
    evidence.uploaded_at = evidence.captured_at
    db.session.commit()
    fields = {"rationale": REASON, "observed_at": datetime.utcnow().isoformat(),
              "end_km": "45010", "symptom_result": "confirmed_absent", "conditions_met": "yes",
              "evidence_id": str(evidence.id), "procedure": "Synthetic verified repeat operation.",
              "limitations": "Only the specific symptom and protocol were reviewed.",
              "evidence_relevance": "The synthetic evidence documents the relevant operation."}
    with pytest.raises(ObservationError):
        submit(advisor, 1, "verified", fields)
    review_evidence(reviewer_user_id=advisor.id, evidence_id=evidence.id,
                    decision="accepted", reason_code="advisor_verified")
    db.session.commit()
    with pytest.raises(ObservationError):
        submit(advisor, 1, "verified", fields)
    link_evidence_to_reported_concern(reviewer_user_id=advisor.id, evidence_id=evidence.id,
                                      concern_id=concern.id)
    db.session.commit()
    with pytest.raises(ObservationError, match="Required operation"):
        submit(advisor, 1, "verified", {**fields, "end_km": "45000"})
    with pytest.raises(ObservationError, match="customer silence"):
        submit(advisor, 1, "verified", {**fields, "symptom_result": ""})
    with pytest.raises(ObservationError):
        submit(advisor, 0, "verified", fields)
    verified = submit(advisor, 1, "verified", fields)
    db.session.commit()
    assert verified.version == 2
    assert protocol_projection(car, ownership)[0][0]["state"] == "verified"
    assert concern.status == "reported"
    assert calculate_vehicle_health(car, ownership)["health_status"] == "attention"
    assert ObservationDecision.query.count() == 2
    assert plan.plan == verified.plan
    verified.rationale = "Attempt to rewrite an immutable professional decision."
    with pytest.raises(ValueError, match="append-only"):
        db.session.flush()
    db.session.rollback()

    context = resolve_rina_vehicle_context(user_id=owner.id, car_id=car.id)
    memory = RinaMemoryBundle(owner.id, car.id, context.authority, (), (), ())
    payload = _trusted_context_payload(context=context, memory=memory,
                                       message="The review date passed. Why am I not Stable?")
    assert payload["vehicle_health"]["observation_readiness"]["protocols"][0]["state"] == "verified"
    assert REASON not in json.dumps(payload)
    assert "elapsed time or a review date never grants clearance" in _instructions(context=context)

    recurrence = submit(advisor, 2, "recurrence", {"rationale": "The symptom was reported again after verification."})
    db.session.commit()
    assert recurrence.version == 3
    assert protocol_projection(car, ownership)[0][0]["state"] == "recurrence"
    assert not calculate_vehicle_health(car, ownership)["observation_readiness"]["ready_for_health_review"]
    assert ObservationDecision.query.count() == 3


def test_critical_findings_take_priority_and_cannot_be_monitored_away(app):
    _, advisor, _, car, ownership, concern = _fixture()
    _assessment(car, ownership, advisor, datetime.utcnow(), "critical")
    db.session.commit()
    health = calculate_vehicle_health(car, ownership)
    assert health["health_status"] == "critical"
    assert any(r["key"] == "safety" and r["state"] == "outstanding"
               for r in health["observation_readiness"]["requirements"])
    with pytest.raises(ObservationError, match="Critical review"):
        record_observation(car_id=car.id, concern_id=concern.id, actor_user_id=advisor.id,
                           expected_version=0, state="planned", fields=_plan())
    assert ObservationDecision.query.count() == 0


def test_observation_workspace_permissions_and_rendering(app):
    owner, advisor, outsider, car, _, concern = _fixture()
    url = f"/health/advisor/cars/{car.id}/observation"
    for actor in (owner, outsider, advisor):
        browser = app.test_client()
        with app.app_context():
            _sign_in(browser, actor)
        with app.app_context():
            response = browser.get(url)
            if actor.id != advisor.id:
                assert response.status_code == 403
                with browser.session_transaction() as session:
                    csrf = session["_csrf_token"]
                assert browser.post(url, data={"csrf_token": csrf}).status_code == 403
            else:
                assert response.status_code == 200
                assert b"Observation management" in response.data
                assert b"Define or revise monitoring protocol" in response.data
                with browser.session_transaction() as session:
                    csrf = session["_csrf_token"]
                response = browser.post(url, data={"csrf_token": csrf, "concern_id": concern.id,
                    "version": "0", "state": "planned", **_plan()})
                assert response.status_code == 302
    db.session.expire_all()
    assert ObservationDecision.query.count() == 1


def test_registered_owner_health_endpoints_share_conflict_and_observation_gates(app):
    owner, advisor, outsider, car, ownership, concern = _fixture()
    _assessment(car, ownership, advisor, datetime.utcnow() - timedelta(days=1), "critical")
    _assessment(car, ownership, advisor, datetime.utcnow(), "healthy")
    db.session.commit()
    record_observation(car_id=car.id, concern_id=concern.id, actor_user_id=advisor.id,
                       expected_version=0, state="planned", fields=_plan())
    db.session.commit()
    paths = (f"/cars/{car.id}/health", f"/intelligence/cars/{car.id}/health")
    browser = app.test_client()
    with app.app_context():
        _sign_in(browser, owner)
    results = []
    for path in paths:
        with app.app_context():
            response = browser.get(path)
        assert response.status_code == 200
        data = response.get_json()
        assert data["health_status"] == "attention"
        assert data["evidence_reconciliation_required"]
        assert data["evidence_conflict_cases"]
        assert not data["observation_readiness"]["stable_supported"]
        assert data["observation_readiness"]["protocols"][0]["state"] == "planned"
        results.append(data)
    for key in ("health_status", "evidence_reconciliation_required", "evidence_conflict_cases",
                "observation_readiness"):
        assert results[0][key] == results[1][key]
    other = app.test_client()
    with app.app_context():
        _sign_in(other, outsider)
    for path in paths:
        with app.app_context():
            assert other.get(path).status_code == 404
