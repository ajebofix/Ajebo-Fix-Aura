"""AV-BIP-F05: synthetic conflict detection, authorization and history regressions."""
from datetime import datetime, timedelta
import json

import pytest

from evidence.review import review_evidence
from extensions import db
from health.conflict_models import EvidenceConflictDecision
from models import CarOwnership, Consultation, VehicleAssessment
from services.evidence_conflicts import (
    ConflictError, _source, conflict_projection, detect_candidates, record_decision,
)
from services.rina_context_resolver import resolve_rina_vehicle_context
from services.rina_memory_service import RinaMemoryBundle
from services.rina_provider_context import _instructions, _trusted_context_payload
from services.vehicle_intelligence import calculate_vehicle_health
from test_authority_product_surfaces import _car, _own, _sign_in, _user
from test_evidence_timeline import _evidence


NOW = datetime(2026, 11, 30, 12)
REASON = "The competing records require a scope-specific professional review."
METHOD = "Compare the documented observations and repeat the applicable verification."


def source(key, scope, finding, observed=None, recorded=None, provenance="professional_observation",
           source_type="treatment_outcome", visibility="client"):
    return _source(key, scope, finding, observed, recorded, 1, provenance, visibility, source_type)


def test_detection_distinguishes_recurrence_scope_and_time():
    old = source("a", "outcome:action:1", "resolved", NOW, NOW, "reviewed_evidence")
    contradictory = source("b", "outcome:action:1", "deteriorating", NOW, NOW + timedelta(hours=1))
    different_component = source("c", "outcome:action:2", "deteriorating", NOW, NOW)
    later = source("d", "outcome:action:1", "deteriorating", NOW + timedelta(days=1),
                   NOW + timedelta(days=1))
    assert not detect_candidates([old, different_component])
    assert {x["kind"] for x in detect_candidates([old, contradictory]).values()} == {"outcome_disagreement"}
    assert {x["kind"] for x in detect_candidates([old, later]).values()} == {"possible_recurrence"}
    healthy = source("a", "system:engine", "healthy", None, NOW, source_type="assessment")
    monitoring = source("b", "system:engine", "monitoring", None, NOW + timedelta(days=1),
                        source_type="assessment")
    assert not detect_candidates([healthy, monitoring])
    critical = source("c", "system:engine", "critical", None, NOW - timedelta(days=1),
                      source_type="assessment")
    assert {x["kind"] for x in detect_candidates([critical, healthy]).values()} == {"critical_change_review"}
    same_time = source("d", "system:engine", "critical", None, NOW, source_type="assessment")
    assert {x["kind"] for x in detect_candidates([healthy, same_time]).values()} == {"assessment_disagreement"}


def test_reopened_concern_and_work_attestation_preserve_distinct_claims():
    closed = source("event:1", "concern:7", "resolved", NOW, NOW, source_type="concern.resolved")
    reopened = source("event:2", "concern:7", "open", NOW + timedelta(days=1),
                      NOW + timedelta(days=1), "client_report", "concern.reopened")
    assert {x["kind"] for x in detect_candidates([closed, reopened]).values()} == {"possible_recurrence"}
    completed = source("action:1", "work:1", "performed", NOW, None,
                       "recorded_completion_not_outcome_verification", "treatment_action")
    old_denial = source("attestation:1", "work:1", "not_performed", NOW - timedelta(days=1),
                        NOW, "advisor_firsthand", "retrospective_attestation")
    newer_denial = source("attestation:2", "work:1", "not_performed", NOW + timedelta(days=1),
                          NOW + timedelta(days=1), "advisor_firsthand", "retrospective_attestation")
    assert not detect_candidates([completed, old_denial])
    assert {x["kind"] for x in detect_candidates([completed, newer_denial]).values()} == {"work_disagreement"}


def _assessment(car, ownership, advisor, when, engine="healthy"):
    consultation = Consultation(car_id=car.id, ownership_id=ownership.id,
                                advisor_id=advisor.id, client_id=ownership.user_id,
                                status="completed", scheduled_for=when)
    db.session.add(consultation)
    db.session.flush()
    row = VehicleAssessment(car_id=car.id, consultation_id=consultation.id,
                            advisor_id=advisor.id, finalized_by=advisor.id,
                            status="finalized", is_finalized=True, finalized_at=when,
                            vin=car.vin, mileage_at_assessment=car.current_mileage,
                            engine_status=engine, transmission_status="healthy",
                            suspension_status="healthy", electrical_status="healthy",
                            cooling_status="healthy")
    db.session.add(row)
    db.session.flush()
    return row


def test_review_authority_and_immutable_history(app):
    owner = _user(suffix=981)
    advisor = _user(suffix=982, role="admin")
    second_advisor = _user(suffix=983, role="admin")
    outsider = _user(suffix=984)
    car = _car(suffix=981)
    ownership = _own(owner=owner, car=car, suffix=981)
    old = _assessment(car, ownership, advisor, NOW - timedelta(days=3), "critical")
    db.session.commit()
    assert calculate_vehicle_health(car, ownership)["health_status"] == "critical"
    latest = _assessment(car, ownership, second_advisor, NOW - timedelta(days=1), "healthy")
    db.session.commit()
    cases, history, _ = conflict_projection(car, ownership)
    assert len(cases) == 1 and not history
    case = cases[0]
    assert case["kind"] == "critical_change_review"
    assert {s["key"] for s in case["sources"]} == {f"assessment:{old.id}:engine", f"assessment:{latest.id}:engine"}
    assert all("not_independently_verified" in s["provenance"] for s in case["sources"])
    health = calculate_vehicle_health(car, ownership, for_review=True)
    assert health["health_status"] == "attention"
    assert health["evidence_reconciliation_required"]
    initial_token = health["evidence_context"]["token"]

    def decision(actor, version, state, **kwargs):
        return record_decision(car_id=car.id, actor_user_id=actor.id, case_key=case["case_key"],
                               expected_version=version, state=state, rationale=REASON,
                               verification_required=METHOD, **kwargs)

    with pytest.raises(PermissionError):
        decision(owner, 0, "under_review")
    with pytest.raises(PermissionError):
        decision(outsider, 0, "under_review")
    with pytest.raises(ConflictError):
        decision(advisor, 0, "reconciled")
    first = decision(advisor, 0, "under_review")
    db.session.commit()
    assert first.version == 1
    with pytest.raises(ConflictError):
        decision(advisor, 0, "monitoring")
    with pytest.raises(ConflictError):
        decision(advisor, 1, "reconciled", resolution_kind="condition_changed")
    assert calculate_vehicle_health(car, ownership, for_review=True)["evidence_context"]["token"] != initial_token

    # Rina sees structured, scoped uncertainty and not private rationale.
    for actor in (owner, advisor):
        context = resolve_rina_vehicle_context(user_id=actor.id, car_id=car.id)
        memory = RinaMemoryBundle(actor.id, car.id, context.authority, (), (), ())
        payload = _trusted_context_payload(context=context, memory=memory,
                                           message="Which mechanic is correct about my engine?")
        assert payload["vehicle_health"]["evidence_reconciliation_required"]
        assert payload["vehicle_health"]["evidence_conflict_cases"]
        assert REASON not in json.dumps(payload)
        assert "without selecting a winner" in _instructions(context=context)
    # Pending evidence cannot clear the conflict. Accepted current-ownership
    # evidence plus specific advisor relevance and method may reconcile it.
    evidence = _evidence(car=car, uploader=owner, suffix=981)
    with pytest.raises(ConflictError):
        decision(advisor, 1, "reconciled", resolution_kind="condition_changed",
                 evidence_id=evidence.id, evidence_relevance=REASON)
    review_evidence(reviewer_user_id=advisor.id, evidence_id=evidence.id,
                    decision="accepted", reason_code="advisor_verified")
    db.session.commit()
    with pytest.raises(ConflictError):
        decision(advisor, 1, "reconciled", resolution_kind="finding_supported",
                 evidence_id=evidence.id, evidence_relevance=REASON)
    final = decision(second_advisor, 1, "reconciled", resolution_kind="condition_changed",
                     evidence_id=evidence.id, evidence_relevance="The repeat test documents the changed condition of this engine.")
    db.session.commit()
    assert final.version == 2
    cases, history, _ = conflict_projection(car, ownership)
    assert cases[0]["state"] == "reconciled"
    assert [r.state for r in history] == ["under_review", "reconciled"]
    assert history[0].sources == history[1].sources
    assert old.engine_status == "critical" and latest.engine_status == "healthy"
    assert not calculate_vehicle_health(car, ownership)["evidence_reconciliation_required"]
    # Reconciliation does not itself grant Stable; separate health review required.
    assert calculate_vehicle_health(car, ownership)["health_status"] == "attention"
    first.rationale = "This must not silently rewrite a published decision."
    with pytest.raises(ValueError, match="append-only"):
        db.session.flush()
    db.session.rollback()
    evidence.review_status = "deleted"
    evidence.deleted_at = NOW
    db.session.commit()
    assert conflict_projection(car, ownership)[0][0]["state"] == "monitoring"
    assert calculate_vehicle_health(car, ownership)["evidence_reconciliation_required"]
    assert EvidenceConflictDecision.query.count() == 2


def test_ownership_and_advisor_route_boundaries(app):
    owner = _user(suffix=985)
    advisor = _user(suffix=986, role="admin")
    outsider = _user(suffix=987)
    car = _car(suffix=985)
    ownership = _own(owner=owner, car=car, suffix=985)
    prior = CarOwnership(car_id=car.id, user_id=outsider.id, is_active=False,
                         start_date=NOW - timedelta(days=50), end_date=NOW - timedelta(days=10))
    db.session.add(prior)
    db.session.flush()
    _assessment(car, prior, advisor, NOW - timedelta(days=20), "critical")
    _assessment(car, ownership, advisor, NOW - timedelta(days=3), "monitoring")
    _assessment(car, ownership, advisor, NOW - timedelta(days=1), "healthy")
    db.session.commit()
    assert not conflict_projection(car, ownership)[0]
    url = f"/health/advisor/cars/{car.id}/evidence-conflicts"
    browsers = {}
    for name, actor in (("owner", owner), ("advisor", advisor), ("outsider", outsider)):
        browser = app.test_client()
        with app.app_context():
            _sign_in(browser, actor)
        browsers[name] = browser
    for name in ("owner", "outsider"):
        with app.app_context():
            assert browsers[name].get(url).status_code == 403
            with browsers[name].session_transaction() as session:
                csrf = session["_csrf_token"]
            assert browsers[name].post(url, data={"csrf_token": csrf}).status_code == 403
    browser = browsers["advisor"]
    with app.app_context():
        response = browser.get(url)
        assert response.status_code == 200
        assert b"Flag a material discrepancy" in response.data
        assert b"Decision history" in response.data
        assert b"Evidence reconciliation" in response.data
        with browser.session_transaction() as session:
            csrf = session["_csrf_token"]
        # Same-system opposing findings can be registered by an advisor.
        source_ids = [s["key"] for s in conflict_projection(car, ownership)[2]
                      if s["scope"] == "system:engine"]
        response = browser.post(url, data={
            "csrf_token": csrf, "version": 0, "state": "identified",
            "source_a": source_ids[0], "source_b": source_ids[1],
            "rationale": REASON, "verification_required": METHOD,
        })
        assert response.status_code == 302
    db.session.expire_all()
    assert EvidenceConflictDecision.query.count() == 1
    assert calculate_vehicle_health(car, ownership)["evidence_reconciliation_required"]
