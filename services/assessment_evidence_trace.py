"""F12: read-only explanation of canonical health inputs, not another health engine.

Internal source keys are retained only in the existing professional snapshot JSON.
Owner projections contain bounded structured facts, never raw notes, IDs or media.
"""
from datetime import datetime

from evidence.access_scope import client_evidence_in_scope, reviewed_evidence_anchor
from evidence.models import EvidenceLink
from health.observation_models import ObservationDecision
from models import CarFault, Consultation, TreatmentPlan, VehicleAssessment, VehicleEvent, VehicleHealthSnapshot
from services.health_evidence import utc_naive, verified_action_outcome
from treatment.models import TreatmentAction, TreatmentOutcome


LABELS = {"healthy": "Stable", "attention": "Under Observation", "critical": "Critical Review Required"}
REASONS = {
    "Mileage data unavailable": "mileage",
    "No maintenance history on record": "maintenance_missing",
    "Reported concerns influencing monitoring status": "concerns",
    "Reported concerns remain unresolved.": "concerns",
    "Driving behavior may increase wear risk": "behavior",
    "Predictive indicators detected": "prediction",
    "No finalized professional assessment is recorded.": "assessment_missing",
    "The finalized assessment contains findings requiring review.": "assessment_findings",
    "Assessment corrections require a reconciled professional assessment.": "correction",
    "Post-repair outcome verification remains outstanding.": "repair",
    "Recorded treatment actions remain open.": "treatment",
    "Conflicting or recurring evidence requires professional reconciliation.": "conflict",
    "Observation protocol verification remains outstanding.": "monitoring",
    "Overall health review is awaiting advisor approval.": "review_missing",
    "Supporting records changed after the previous review.": "review_changed",
    "The documented review window has expired or is unknown.": "review_expired",
    "Recorded professional review requires attention.": "review_attention",
}
SYSTEMS = ("engine", "transmission", "suspension", "electrical", "cooling")
SIGNALS = {"engine", "suspension", "transmission", "brake", "electrical", "cooling", "body_repair"}
STATES = {"healthy", "attention", "critical", "monitoring", "reported", "under_review",
          "resolved", "planned", "scheduled", "in_progress", "completed", "deferred", "cancelled",
          "improving", "stable", "deteriorating", "recurring", "insufficient_evidence",
          "verified", "recurrence", "escalated", "evidence_required", "not_defined"}


def _date(value):
    return value.isoformat() if value is not None else None


def _state(value):
    return value.replace("_", " ").capitalize() if value in STATES else "Not established"


def _code(reason):
    if reason.endswith(" system signal(s) detected"):
        return "system_signal"
    return REASONS.get(reason, "unlinked")


def _card(category, title, finding, status, source, *, observed=None, recorded=None, reviewed=None,
          record_title=None, record_summary=None):
    return dict(category=category, title=title, finding=finding, verification=status,
                source=source, observed_at=_date(observed), recorded_at=_date(recorded),
                reviewed_at=_date(reviewed),
                record_title=(record_title or "").strip()[:200] or None,
                record_summary=(record_summary or "").strip()[:500] or None)


def _catalog(car, ownership):
    """Build a current permission catalog independently of the health input set.

    Only active-stewardship, client-visible structured records are eligible.
    Unknown historical attribution is deliberately not inferred.
    """
    if not ownership or not ownership.is_active or ownership.car_id != car.id:
        return {}, {}, {}, {}, {}
    events = VehicleEvent.query.filter_by(car_id=car.id, ownership_id=ownership.id,
                                          is_deleted=False, visibility="client").all()
    corrected = {e.correction_of_event_id for e in events if e.correction_of_event_id}
    events = {e.id: e for e in events if e.id not in corrected}
    catalog, subjects = {}, {}
    def put(key, value, subject=None):
        catalog[key] = value
        if subject:
            subjects[key] = subject

    assessments = VehicleAssessment.query.join(Consultation).filter(
        VehicleAssessment.car_id == car.id, Consultation.car_id == car.id,
        Consultation.ownership_id == ownership.id, VehicleAssessment.status == "finalized",
        VehicleAssessment.is_finalized.is_(True), VehicleAssessment.finalized_at.isnot(None),
        VehicleAssessment.finalized_by.isnot(None),
    ).all()
    for a in assessments:
        finding = "; ".join(f"{s.capitalize()}: {_state(getattr(a, s + '_status'))}" for s in SYSTEMS)
        put(f"assessment:{a.id}", _card("professional_assessment", "Professional assessment", finding,
            "Finalized professional finding — not independent diagnostic verification",
            "Professional assessment", recorded=a.created_at, reviewed=a.finalized_at), ("assessment", a.id))

    prior_concern_ids = {e.subject_id for e in VehicleEvent.query.filter(
        VehicleEvent.car_id == car.id, VehicleEvent.ownership_id != ownership.id,
        VehicleEvent.subject_type == "reported_concern", VehicleEvent.is_deleted.is_(False)).all()}
    concern_event_ids = {e.subject_id for e in events.values()
                         if e.subject_type == "reported_concern"}
    concerns = {}
    for c in CarFault.query.filter_by(car_id=car.id).all():
        own_report = (c.source == "client" and c.reported_by == ownership.user_id and c.reported_at
                      and ownership.start_date and utc_naive(c.reported_at) >= utc_naive(ownership.start_date))
        if c.id in prior_concern_ids or (not own_report and c.id not in concern_event_ids):
            continue
        # Only owner-authored reports contribute original concern prose.
        category = c.category if c.category in {"observation", "engine & powertrain", "transmission & drivetrain",
            "brakes", "electrical & electronics", "fuel & emissions", "body & interior",
            "cooling & HVAC", "suspension & steering", "warning_light", "other"} else "vehicle concern"
        concerns[c.id] = c
        put(f"concern:{c.id}", _card("reported_observation", "Reported concern — " + category.replace("_", " "),
            "Recorded concern state: " + _state(c.status),
            "Reported observation; not a confirmed diagnosis",
            "Client report" if c.source == "client" else "Recorded observation",
            observed=c.observed_at, recorded=c.reported_at,
            reviewed=c.reviewed_at if c.reviewed_by else None,
            record_title=c.title if own_report else None,
            record_summary=c.description if own_report else None), ("reported_concern", c.id))

    plans = {p.id for p in TreatmentPlan.query.join(Consultation).filter(
        TreatmentPlan.car_id == car.id, Consultation.car_id == car.id,
        Consultation.ownership_id == ownership.id).all()}
    actions = {a.id: a for a in TreatmentAction.query.filter_by(car_id=car.id, visibility="client").all()
               if a.treatment_plan_id in plans}
    for a in actions.values():
        completed = a.status == "completed"
        put(f"action:{a.id}", _card("repair_completion" if completed else "treatment_record",
            "Repair completion record" if completed else "Treatment action",
            "Recorded intervention state: " + _state(a.status),
            "Completed intervention — outcome not implied" if completed else "Recorded care activity",
            "Treatment record", observed=a.completed_at if completed else a.started_at,
            recorded=a.created_at, record_title=a.title, record_summary=a.client_summary), ("treatment_action", a.id))
    outcomes = {o.id: o for o in TreatmentOutcome.query.filter_by(car_id=car.id, visibility="client").all()
                if o.treatment_plan_id in plans and o.treatment_action_id in actions
                and actions[o.treatment_action_id].treatment_plan_id == o.treatment_plan_id}
    for o in outcomes.values():
        professional = o.provenance_kind in {"reviewed_evidence", "professional_observation"}
        put(f"outcome:{o.id}", _card("post_repair_outcome", "Post-repair outcome",
            "Recorded outcome: " + _state(o.progression_direction),
            "Professionally recorded outcome" if professional else "Outcome not professionally verified",
            "Reviewed evidence" if o.provenance_kind == "reviewed_evidence" else
            ("Professional observation" if professional else "Recorded observation"),
            observed=o.observed_at, recorded=o.created_at, record_summary=o.summary), ("treatment_outcome", o.id))

    for e in events.values():
        if e.event_type not in SIGNALS | {"service", "driver_behavior", "prediction", "assessment.corrected",
                                         "concern.resolved", "concern.reopened", "concern.reported"}:
            continue
        if e.subject_type == "reported_concern" and e.subject_id not in concerns:
            continue
        category = "maintenance_record" if e.event_type == "service" else "recorded_signal"
        title = {"service": "Maintenance record", "driver_behavior": "Recorded driving indicator",
                 "prediction": "Recorded predictive indicator", "assessment.corrected": "Assessment correction",
                 "concern.resolved": "Recorded concern closure", "concern.reopened": "Concern reopened",
                 "concern.reported": "Concern reported"}.get(e.event_type, e.event_type.capitalize() + " system record")
        finding = "Recorded care information"
        if e.event_type in SIGNALS and e.severity in {"low", "medium", "high", "critical"}:
            finding += "; recorded severity: " + e.severity + "."
        put(f"event:{e.id}", _card(category, title, finding,
            "Recorded activity — not independent diagnostic verification", "Vehicle care record",
            observed=e.occurred_at or e.event_date, recorded=e.recorded_at), ("vehicle_event", e.id))

    for p in ObservationDecision.query.filter_by(car_id=car.id, ownership_id=ownership.id).all():
        if p.concern_id in concerns:
            put(f"protocol:{p.concern_id}:{p.version}", _card("monitoring_outcome", "Observation protocol decision",
                "Recorded decision: " + _state(p.state),
                "Professional protocol decision — not overall health clearance",
                "Observation record", recorded=p.created_at), None)

    for row in VehicleHealthSnapshot.query.filter_by(car_id=car.id, ownership_id=ownership.id,
                                                     triggered_by="advisor_health_review").all():
        if row.reviewed_by_user_id:
            put(f"review:{row.id}", _card("health_review", "Professional health review",
                "Recorded status: " + LABELS.get(row.health_status, "Not established"),
                "Recorded professional decision — not live diagnostics",
                "Overall health review", reviewed=row.created_at))

    # Accepted material is associated only by a governed link plus current
    # ownership review/link events, never by vehicle membership alone.
    review_events = {}
    linked = {}
    for e in sorted(events.values(), key=lambda r: r.id):
        if e.subject_type != "vehicle_evidence":
            continue
        if e.event_type == "evidence.reviewed":
            review_events[e.subject_id] = e
        elif e.event_type == "evidence.linked" and isinstance(e.data, dict):
            if isinstance(e.data.get("link_id"), int):
                linked[e.data["link_id"]] = e
    for link in EvidenceLink.query.filter_by(car_id=car.id).all():
        event = linked.get(link.id)
        review = review_events.get(link.evidence_id)
        ev = link.evidence
        if (not event or event.subject_id != link.evidence_id or not review or review.new_state != "accepted"
                or not ev or not client_evidence_in_scope(ev, ownership)
                or ev.review_status != "accepted" or ev.storage_state != "available" or ev.deleted_at
                or not ev.reviewed_at or not ev.reviewed_by_user_id
                or (ev.retention_until and utc_naive(ev.retention_until) <= datetime.utcnow())
                or link.relationship_type not in {"supports", "documents"}):
            continue
        if (event.data.get("linked_subject_type") != link.subject_type
                or event.data.get("linked_subject_id") != link.subject_id
                or event.data.get("relationship_type") != link.relationship_type):
            continue
        subject = (link.subject_type, link.subject_id)
        if subject not in subjects.values():
            continue
        key = f"document:{ev.id}:{link.id}"
        put(key, _card("accepted_evidence", "Accepted " + ("image" if ev.evidence_type == "image" else "supporting material"),
            "Linked to the relevant care record",
            "Accepted supporting evidence — not proof of diagnosis",
            "Reviewed vehicle evidence", observed=ev.captured_at, recorded=ev.uploaded_at, reviewed=ev.reviewed_at), subject)
    return catalog, subjects, concerns, actions, outcomes


def build_assessment_trace(car, ownership, evidence, health, review):
    catalog, subjects, _, _, _ = _catalog(car, ownership)
    all_actions = {a.id: a for a in TreatmentAction.query.filter_by(car_id=car.id).all()}
    all_outcomes = TreatmentOutcome.query.filter_by(car_id=car.id).all()
    refs = evidence["refs"]
    associations = {}
    def associate(code, keys):
        associations.setdefault(code, set()).update(keys)
    assessment = refs.get("assessment")
    if assessment:
        key = f"assessment:{assessment[0]}"
        associate("assessment_findings", [key])
        associate("assessment_basis", [key])
    open_concerns = [f"concern:{r[0]}" for r in refs["concerns"] if r[1] != "resolved"]
    associate("concerns", open_concerns)
    for r in refs["actions"]:
        key = f"action:{r[0]}"
        if r[1] in {"planned", "scheduled", "in_progress", "deferred"}:
            associate("treatment", [key])
        if r[1] == "completed":
            a = all_actions.get(r[0])
            related = [o for o in all_outcomes if a and o.treatment_action_id == a.id
                       and o.treatment_plan_id == a.treatment_plan_id and o.observed_at is not None
                       and a.completed_at and utc_naive(o.observed_at) >= utc_naive(a.completed_at)]
            if related:
                latest = max(utc_naive(o.observed_at) for o in related)
                related = [o for o in related if utc_naive(o.observed_at) == latest]
            keys = [key] + [f"outcome:{o.id}" for o in related]
            if a is None or not verified_action_outcome(a, all_outcomes):
                associate("repair", keys)
            else:
                associate("verified_outcome", keys)
    for row in refs["events"]:
        key = f"event:{row[0]}"
        code = ("system_signal" if row[1] in SIGNALS else
                {"service": "maintenance_basis", "driver_behavior": "behavior", "prediction": "prediction",
                 "assessment.corrected": "correction"}.get(row[1]))
        if code:
            associate(code, [key])
    for p in evidence["protocols"]:
        key = f"protocol:{p['concern_id']}:{p['version']}"
        if key in catalog:
            catalog[key] = {**catalog[key], "finding": catalog[key]["finding"] +
                            "; current effective state: " + _state(p["state"])}
        associate("monitoring" if p["state"] != "verified" else "verified_monitoring",
                  [f"concern:{p['concern_id']}", key])
    if review and review.reviewed_by_user_id:
        for code in ("review_changed", "review_expired", "review_attention"):
            associate(code, [f"review:{review.id}"])
        if health["health_status"] == "healthy":
            associate("review_basis", [f"review:{review.id}"])
    # Use exact F05 source pointers, not textual matching. Both sources must
    # still be eligible for this ownership and visible to the owner.
    conflicts = []
    if evidence["conflicts"]["open_count"]:
        from services.evidence_conflicts import conflict_projection
        cases, _, _ = conflict_projection(car, ownership)
        for case in cases:
            if case["state"] == "reconciled":
                continue
            keys = []
            for source in case["sources"]:
                key = source["key"]
                if key.startswith("assessment:"):
                    key = ":".join(key.split(":")[:2])
                if source["visibility"] != "client" or key not in catalog:
                    keys = []
                    break
                keys.append(key)
            if not keys:
                continue
            associate("conflict", keys)
            scope = case.get("scope", "")
            system = scope.split(":")[-1] if scope.startswith("system:") else None
            if system not in SYSTEMS:
                system = None
            conflicts.append({"keys": keys, "system": system, "state": "Professional reconciliation required",
                              "findings": [{"finding": _state(source.get("finding")),
                                            "recorded_at": source.get("recorded_at"),
                                            "observed_at": source.get("observed_at")}
                                           for source in case["sources"]]})
            if len(conflicts) >= 12:
                break
    reasons = []
    seen = set()
    explanations = list(health["risk_reasons"])
    if evidence["critical"] and assessment:
        explanations.append("Finalized professional assessment records a critical system finding or immediate risk.")
        associate("critical_assessment", [f"assessment:{assessment[0]}"])
    for reason in explanations:
        code = ("critical_assessment" if reason.startswith("Finalized professional assessment records a critical")
                else _code(reason))
        if (code, reason) in seen:
            continue
        seen.add((code, reason))
        keys = sorted(associations.get(code, set()))
        visible = [k for k in keys if k in catalog]
        linked = [k for k, subject in subjects.items() if k.startswith("document:")
                  and subject in {subjects.get(v) for v in visible}]
        reasons.append({"code": code, "reason": reason, "keys": visible + sorted(linked),
                        "limited": not visible or len(visible) != len(keys) or
                        (code == "conflict" and evidence["conflicts"]["open_count"] > len(conflicts))})
    # Evidence basis and recorded verified outcomes are contextual, not
    # claims that every input supports the final status.
    basis = []
    for code in ("assessment_basis", "maintenance_basis", "verified_outcome", "verified_monitoring", "review_basis"):
        for key in sorted(associations.get(code, set())):
            if key in catalog:
                basis.append(key)
    basis += [k for k, subject in subjects.items() if k.startswith("document:")
              and subject in {subjects.get(v) for v in basis}]
    keys = set(basis) | {k for r in reasons for k in r["keys"]}
    # Cap presentation, retaining explicit incompleteness; snapshot is bounded too.
    ordered = list(dict.fromkeys([k for r in reasons for k in r["keys"]] + basis))
    kept = set(ordered[:40])
    for reason in reasons:
        reason["limited"] = reason["limited"] or any(k not in kept for k in reason["keys"])
        reason["keys"] = list(dict.fromkeys(k for k in reason["keys"] if k in kept))
    trace = {"version": 1, "reasons": reasons, "records": {k: catalog[k] for k in ordered[:40]},
             "basis": list(dict.fromkeys(k for k in basis if k in kept)), "limited": len(keys) > len(kept),
             "conflicts": [c for c in conflicts if all(k in kept for k in c["keys"])],
             "conflict_details_limited": evidence["conflicts"]["open_count"] > len(conflicts),
             "assessment_finalized_at": health["last_assessed_at"],
             "review_window": health["evidence_freshness"],
             "next_review_at": health["next_review_at"]}
    return trace, catalog


def publish_trace(trace, catalog):
    """Recheck live visibility for frozen material; never replace frozen facts."""
    records = []
    numbers = {}
    text_withheld = False
    for key, row in trace.get("records", {}).items():
        if key not in catalog:
            continue
        numbers[key] = len(records) + 1
        card = {**row}
        # Never reintroduce frozen prose changed or redacted in the source.
        for field in ("record_title", "record_summary"):
            if card.get(field) != catalog[key].get(field):
                card[field] = None
                text_withheld = True
        if key.startswith("document:"):
            card["source_anchor"] = reviewed_evidence_anchor(int(key.split(":")[1]))
        records.append({"number": numbers[key], **card})
    reasons = [{"code": r["code"], "reason": r["reason"],
                "records": [numbers[k] for k in r["keys"] if k in numbers],
                "limited": r["limited"] or any(k not in numbers for k in r["keys"])}
               for r in trace.get("reasons", [])]
    conflicts = [{k: v for k, v in c.items() if k != "keys"} for c in trace.get("conflicts", [])
                 if c.get("keys") and all(key in numbers for key in c["keys"])]
    return {"records": records, "reasons": reasons,
            "basis": [numbers[k] for k in trace.get("basis", []) if k in numbers],
            "limited": bool(text_withheld or trace.get("limited") or len(records) != len(trace.get("records", {}))
                            or any(r["limited"] for r in reasons)),
            "conflicts": conflicts,
            "conflict_details_limited": bool(trace.get("conflict_details_limited") or
                len(conflicts) != len(trace.get("conflicts", []))),
            "assessment_finalized_at": trace.get("assessment_finalized_at"),
            "review_window": trace.get("review_window"), "next_review_at": trace.get("next_review_at")}


def historical_traces(car, ownership, catalog):
    rows = VehicleHealthSnapshot.query.filter_by(car_id=car.id, ownership_id=ownership.id,
        triggered_by="advisor_health_review").order_by(VehicleHealthSnapshot.created_at.desc(),
        VehicleHealthSnapshot.id.desc()).limit(12).all()
    history = []
    for row in rows:
        frozen = (row.evidence_context or {}).get("assessment_trace_v1")
        # Frozen facts only; live catalog is used solely as a disclosure filter.
        projection = publish_trace(frozen, catalog) if frozen else None
        history.append({"status": LABELS.get(row.health_status, "Recorded health status"),
                        "reviewed_at": _date(row.created_at), "next_review_at": _date(row.review_due_at),
                        "trace": projection,
                        "legacy_reasons": [r for r in (row.reasons or []) if isinstance(r, str)
                                           and _code(r) != "unlinked"] if not frozen else []})
    return history
