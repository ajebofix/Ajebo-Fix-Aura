"""Bounded conflict detection and accountable reconciliation; no source mutation."""
from datetime import datetime
import hashlib
import json

from evidence.models import EvidenceLink, VehicleEvidence
from extensions import db
from health.conflict_models import EvidenceConflictDecision
from models import Car, CarOwnership, Consultation, TreatmentPlan, VehicleAssessment, VehicleEvent
from security.access import resolve_vehicle_authority
from treatment.models import TreatmentAction, TreatmentOutcome
from treatment.reconciliation_models import TreatmentReconciliation

SYSTEMS = ("engine", "transmission", "suspension", "electrical", "cooling")
STATES = {"identified", "awaiting_evidence", "under_review", "monitoring", "reconciled"}
RESOLUTIONS = {"condition_changed", "scope_difference", "finding_supported", "finding_not_supported"}


class ConflictError(ValueError):
    pass


def _iso(value):
    return value.isoformat() if value is not None else None


def _source(key, scope, finding, observed, recorded, actor, provenance, visibility, source_type):
    return dict(key=key, scope=scope, finding=finding, observed_at=_iso(observed),
                recorded_at=_iso(recorded), actor_user_id=actor, provenance=provenance,
                visibility=visibility, source_type=source_type)


def _pair(a, b, kind):
    ordered = sorted([a, b], key=lambda row: row["key"])
    key = hashlib.sha256(json.dumps(ordered, sort_keys=True).encode()).hexdigest()
    return dict(case_key=key, kind=kind, scope=a["scope"], sources=ordered)


def _opposes(a, b):
    if a["scope"] != b["scope"] or a["key"] == b["key"]:
        return False
    values = {a["finding"], b["finding"]}
    if a["scope"].startswith("system:"):
        return "healthy" in values and bool(values & {"monitoring", "attention", "critical"})
    return values in ({"resolved", "open"}, {"resolved", "deteriorating"},
                      {"resolved", "recurring"}, {"performed", "not_performed"})


def detect_candidates(sources):
    """Same-subject review candidates, not proven contradictions or diagnoses."""
    groups = {}
    for row in sources:
        groups.setdefault(row["scope"], []).append(row)
    result = {}
    for scope, group in groups.items():
        ordered = sorted(group, key=lambda r: (r["recorded_at"] or r["observed_at"] or "", r["key"]))
        if scope.startswith("system:"):
            # Do not automatically flag all changed system statuses.
            # Previously critical -> healthy needs review; same finalization time
            # may indicate disagreement, but is not proof of simultaneous inspection.
            for a, b in zip(ordered, ordered[1:]):
                if a["finding"] == "critical" and b["finding"] == "healthy":
                    p = _pair(a, b, "critical_change_review")
                    result[p["case_key"]] = p
                elif _opposes(a, b) and a["recorded_at"] and a["recorded_at"] == b["recorded_at"]:
                    p = _pair(a, b, "assessment_disagreement")
                    result[p["case_key"]] = p
        elif scope.startswith("concern:"):
            last_resolved = None
            for row in ordered:
                if row["finding"] == "resolved":
                    last_resolved = row
                elif row["source_type"] == "concern.reopened" and last_resolved:
                    p = _pair(last_resolved, row, "possible_recurrence")
                    result[p["case_key"]] = p
                    last_resolved = None
        elif scope.startswith("outcome:"):
            by_observation = {}
            for row in ordered:
                if row["observed_at"]:
                    by_observation.setdefault(row["observed_at"], []).append(row)
            for same_time in by_observation.values():
                for index, a in enumerate(same_time):
                    for b in same_time[index + 1:]:
                        if _opposes(a, b):
                            p = _pair(a, b, "outcome_disagreement")
                            result[p["case_key"]] = p
            for a, b in zip(ordered, ordered[1:]):
                if (a["finding"] == "resolved" and b["finding"] in {"deteriorating", "recurring"}
                        and a["observed_at"] and b["observed_at"] and a["observed_at"] < b["observed_at"]):
                    p = _pair(a, b, "possible_recurrence")
                    result[p["case_key"]] = p
        elif scope.startswith("work:"):
            performed = [r for r in ordered if r["finding"] == "performed"]
            denied = [r for r in ordered if r["finding"] == "not_performed"]
            for a in performed:
                for b in denied:
                    if a["observed_at"] and b["observed_at"] and b["observed_at"][:10] >= a["observed_at"][:10]:
                        p = _pair(a, b, "work_disagreement")
                        result[p["case_key"]] = p
    return result


def collect_sources(car, ownership, events=None):
    """Project existing same-stewardship structured claims; never copy private prose."""
    if events is None:
        events = VehicleEvent.query.filter_by(car_id=car.id, ownership_id=ownership.id,
                                              is_deleted=False).all()
    events = [e for e in events if e.car_id == car.id and e.ownership_id == ownership.id
              and not e.is_deleted and e.visibility in {"client", "advisor", "internal"}]
    corrected_ids = {e.correction_of_event_id for e in events if e.correction_of_event_id}
    assessments = VehicleAssessment.query.join(Consultation).filter(
        VehicleAssessment.car_id == car.id, Consultation.car_id == car.id,
        Consultation.ownership_id == ownership.id, VehicleAssessment.is_finalized.is_(True),
        VehicleAssessment.status == "finalized", VehicleAssessment.finalized_at.isnot(None),
        VehicleAssessment.finalized_by.isnot(None),
    ).all()
    sources = []
    for a in assessments:
        for system in SYSTEMS:
            state = getattr(a, system + "_status")
            if state in {"healthy", "monitoring", "attention", "critical"}:
                sources.append(_source(f"assessment:{a.id}:{system}", f"system:{system}",
                                       state, None, a.finalized_at, a.finalized_by,
                                       "finalized_professional_finding_not_independently_verified", "client", "assessment"))
    for e in events:
        if e.id in corrected_ids:
            continue
        if e.subject_type == "reported_concern" and e.event_type in {"concern.resolved", "concern.reopened", "concern.reported"}:
            state = "resolved" if e.event_type == "concern.resolved" else "open"
            sources.append(_source(f"event:{e.id}", f"concern:{e.subject_id}", state,
                                   e.occurred_at, e.recorded_at, e.actor_user_id,
                                   "client_report" if e.actor_authority == "owner" else "recorded_concern_transition",
                                   e.visibility, e.event_type))
    plan_ids = {p.id for p in TreatmentPlan.query.join(Consultation).filter(
        TreatmentPlan.car_id == car.id, Consultation.car_id == car.id,
        Consultation.ownership_id == ownership.id,
    ).all()}
    event_plan_ids = {e.subject_id for e in events if e.subject_type == "treatment_plan"}
    action_ids = {e.subject_id for e in events if e.subject_type == "treatment_action"}
    all_actions = TreatmentAction.query.filter_by(car_id=car.id).all()
    event_plan_ids.update(a.treatment_plan_id for a in all_actions if a.id in action_ids)
    # Explicitly prior-ownership plans must never be reattributed by a new event.
    plan_ids.update(p.id for p in TreatmentPlan.query.filter_by(car_id=car.id, consultation_id=None).all()
                    if p.id in event_plan_ids)
    actions = {a.id: a for a in all_actions if a.treatment_plan_id in plan_ids}
    for a in actions.values():
        if a.status == "completed" and a.completed_at:
            sources.append(_source(f"action:{a.id}", f"work:{a.id}", "performed",
                                   a.completed_at, None, a.created_by_user_id,
                                   "recorded_completion_not_outcome_verification", a.visibility, "treatment_action"))
    for outcome in TreatmentOutcome.query.filter_by(car_id=car.id).all():
        if outcome.treatment_plan_id not in plan_ids:
            continue
        if outcome.treatment_action_id is not None and outcome.treatment_action_id not in actions:
            continue
        scope = (f"outcome:action:{outcome.treatment_action_id}" if outcome.treatment_action_id
                 else f"outcome:plan:{outcome.treatment_plan_id}")
        sources.append(_source(f"outcome:{outcome.id}", scope, outcome.progression_direction,
                               outcome.observed_at, outcome.created_at, outcome.recorded_by_user_id,
                               outcome.provenance_kind, outcome.visibility, "treatment_outcome"))
    for row in TreatmentReconciliation.query.filter_by(car_id=car.id).all():
        if row.treatment_action_id not in actions or row.kind != "action" or row.finding not in {"performed", "not_performed"}:
            continue
        sources.append(_source(f"attestation:{row.id}", f"work:{row.treatment_action_id}", row.finding,
                               row.occurred_on, row.created_at, row.actor_user_id,
                               row.provenance, "advisor", "retrospective_attestation"))
    return sources


def _accepted_evidence(car_id, ownership_id, evidence_id):
    evidence = db.session.get(VehicleEvidence, evidence_id) if evidence_id else None
    if (evidence is None or evidence.car_id != car_id or evidence.deleted_at is not None
            or evidence.review_status != "accepted" or evidence.storage_state != "available"
            or not evidence.reviewed_at or not evidence.reviewed_by_user_id):
        return None
    event = VehicleEvent.query.filter_by(car_id=car_id, ownership_id=ownership_id,
        subject_type="vehicle_evidence", subject_id=evidence.id, event_type="evidence.reviewed",
        is_deleted=False).order_by(VehicleEvent.id.desc()).first()
    return evidence if event and event.new_state == "accepted" else None


def _evidence_matches_case(evidence, case):
    """Require governed subject linkage wherever the existing schema supports it.

    Assessment systems lack a structured evidence-link subject; the explicit
    professional relevance attestation binds those cases instead.
    """
    scope = case["scope"]
    targets = set()
    if scope.startswith("concern:"):
        targets.add(("reported_concern", int(scope.split(":")[-1])))
    if scope.startswith("work:") or scope.startswith("outcome:action:"):
        targets.add(("treatment_action", int(scope.split(":")[-1])))
    for source in case["sources"]:
        if source["key"].startswith("outcome:"):
            targets.add(("treatment_outcome", int(source["key"].split(":")[-1])))
    if not targets:
        return scope.startswith("system:")
    links = EvidenceLink.query.filter_by(car_id=evidence.car_id, evidence_id=evidence.id).all()
    return any((link.subject_type, link.subject_id) in targets
               and link.relationship_type in {"supports", "documents"} for link in links)


def conflict_projection(car, ownership, events=None):
    sources = collect_sources(car, ownership, events)
    candidates = detect_candidates(sources)
    history = EvidenceConflictDecision.query.filter_by(car_id=car.id, ownership_id=ownership.id).order_by(
        EvidenceConflictDecision.case_key, EvidenceConflictDecision.version).all()
    latest = {}
    for row in history:
        latest[row.case_key] = row
    for key, row in latest.items():
        effective = row.state
        if effective == "reconciled":
            support = _accepted_evidence(car.id, ownership.id, row.supporting_evidence_id)
            if not support or not _evidence_matches_case(support, {"scope": row.scope, "sources": row.sources}):
                effective = "monitoring"
        candidates[key] = dict(case_key=key, kind=row.kind, scope=row.scope, sources=row.sources,
                               state=effective, recorded_state=row.state, version=row.version,
                               reviewer_id=row.actor_user_id, reviewed_at=_iso(row.created_at))
    for row in candidates.values():
        row.setdefault("state", "identified")
        row.setdefault("version", 0)
    return list(candidates.values()), history, sources


def health_conflict_projection(car, ownership, events=None):
    cases, _, _ = conflict_projection(car, ownership, events)
    active = [row for row in cases if row["state"] != "reconciled"]
    visible = []
    for case in active:
        if all(s["visibility"] == "client" for s in case["sources"]):
            visible.append({"kind": case["kind"], "scope": case["scope"], "state": case["state"],
                            "sources": [{k: s[k] for k in ("finding", "observed_at", "recorded_at", "provenance", "source_type")}
                                        for s in case["sources"]]})
    return {"open_count": len(active), "client_cases": visible[:12],
            "fingerprint": sorted((row["case_key"], row["version"], row["state"]) for row in cases)}


def advisor_conflict_context(*, car, ownership, viewer_user_id):
    """Minimized structured context; never forward raw professional rationale."""
    if resolve_vehicle_authority(viewer_user_id, car.id) not in {"advisor", "administrator"}:
        raise PermissionError("Advisor vehicle authority required.")
    cases, _, _ = conflict_projection(car, ownership)
    return [
        {"reference": row["case_key"], "kind": row["kind"], "scope": row["scope"],
         "state": row["state"], "sources": row["sources"]}
        for row in cases if row["state"] != "reconciled"
    ][:12]


def record_decision(*, car_id, actor_user_id, case_key, expected_version, state, rationale,
                    verification_required, resolution_kind=None, evidence_id=None,
                    source_a=None, source_b=None, resolution_source_key=None, evidence_relevance=None):
    if resolve_vehicle_authority(actor_user_id, car_id) not in {"advisor", "administrator"}:
        raise PermissionError("Advisor vehicle authority required.")
    car = Car.query.filter_by(id=car_id).with_for_update().first()
    ownership = CarOwnership.query.filter_by(car_id=car_id, is_active=True).first()
    if not car or not ownership:
        raise ConflictError("Active vehicle record required.")
    rationale = (rationale or "").strip()
    verification_required = (verification_required or "").strip()
    if state not in STATES or not 12 <= len(rationale) <= 3000 or not 12 <= len(verification_required) <= 3000:
        raise ConflictError("Record a decision, substantive rationale and verification requirements.")
    cases, _, sources = conflict_projection(car, ownership)
    by_key = {c["case_key"]: c for c in cases}
    if source_a or source_b:
        index = {row["key"]: row for row in sources}
        a, b = index.get(source_a), index.get(source_b)
        if not a or not b or not _opposes(a, b):
            raise ConflictError("Select opposing findings about the same documented subject.")
        manual = _pair(a, b, "advisor_identified")
        case = by_key.get(manual["case_key"], manual)
    else:
        case = by_key.get(case_key)
    if not case or case.get("version", 0) != expected_version:
        raise ConflictError("Conflict record changed or is unavailable. Refresh before reviewing.")
    version = case.get("version", 0)
    current = case.get("state", "identified")
    if version == 0 and state == "reconciled":
        raise ConflictError("Record the discrepancy before approving reconciliation.")
    if current == "reconciled" and state != "under_review":
        raise ConflictError("Reopen a reconciled case explicitly for professional review.")
    if state == "reconciled" and current != "under_review":
        raise ConflictError("Place the discrepancy under professional review first.")
    evidence = _accepted_evidence(car.id, ownership.id, evidence_id) if evidence_id else None
    if evidence_id and evidence is None:
        raise ConflictError("Supporting evidence must be accepted, available and scoped to this ownership.")
    if state == "reconciled" and (resolution_kind not in RESOLUTIONS or evidence is None):
        raise ConflictError("Reconciliation requires accepted supporting evidence and a documented resolution category.")
    if state == "reconciled" and not _evidence_matches_case(evidence, case):
        raise ConflictError("Link accepted evidence to the affected concern, treatment action or outcome first.")
    evidence_relevance = (evidence_relevance or "").strip()
    if state == "reconciled":
        if not 12 <= len(evidence_relevance) <= 3000:
            raise ConflictError("Explain how the accepted evidence verifies this specific discrepancy.")
        if resolution_kind in {"finding_supported", "finding_not_supported"}:
            if resolution_source_key not in {s["key"] for s in case["sources"]}:
                raise ConflictError("Identify which original finding is supported or not supported.")
        else:
            resolution_source_key = None
    else:
        resolution_kind = None
        resolution_source_key = None
        evidence_relevance = None
    snapshot = None
    if evidence:
        snapshot = dict(evidence_id=evidence.id, reviewed_at=_iso(evidence.reviewed_at),
                        reviewed_by_user_id=evidence.reviewed_by_user_id,
                        review_status=evidence.review_status, captured_at=_iso(evidence.captured_at),
                        uploaded_at=_iso(evidence.uploaded_at))
    row = EvidenceConflictDecision(car_id=car.id, ownership_id=ownership.id, case_key=case["case_key"],
        version=version + 1, state=state, kind=case["kind"], scope=case["scope"], sources=case["sources"],
        actor_user_id=actor_user_id, rationale=rationale, verification_required=verification_required,
        resolution_kind=resolution_kind, resolution_source_key=resolution_source_key,
        evidence_relevance=evidence_relevance, supporting_evidence_id=evidence.id if evidence else None,
        supporting_evidence_snapshot=snapshot, created_at=datetime.utcnow())
    db.session.add(row)
    db.session.flush()
    return row
