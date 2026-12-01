"""F12: a bounded explanation of the canonical health decision, not a second engine.

Internal manifests are stored only with professional snapshots. Public projections
never serialize identifiers, arbitrary event payloads, reviewer prose or media.
"""
from datetime import datetime
from hashlib import sha256

from evidence.models import EvidenceLink, VehicleEvidence
from health.observation_models import ObservationDecision
from models import CarFault, Consultation, TreatmentPlan, VehicleAssessment, VehicleEvent, VehicleHealthSnapshot
from services.health_evidence import utc_naive, verified_action_outcome
from treatment.models import TreatmentAction, TreatmentOutcome


REASONS = {
    "No finalized professional assessment is recorded.": "assessment_missing",
    "The finalized assessment contains findings requiring review.": "assessment_findings",
    "Assessment corrections require a reconciled professional assessment.": "assessment_correction",
    "Reported concerns remain unresolved.": "concerns",
    "Reported concerns influencing monitoring status": "concerns",
    "Post-repair outcome verification remains outstanding.": "repair",
    "Recorded treatment actions remain open.": "treatment",
    "Conflicting or recurring evidence requires professional reconciliation.": "conflict",
    "Observation protocol verification remains outstanding.": "monitoring",
    "No maintenance history on record": "maintenance_missing",
    "Mileage data unavailable": "mileage_missing",
    "Driving behavior may increase wear risk": "behavior",
    "Predictive indicators detected": "prediction",
    "Recorded professional review requires attention.": "review",
    "Overall health review is awaiting advisor approval.": "review_missing",
    "Supporting records changed after the previous review.": "review_changed",
    "The documented review window has expired or is unknown.": "review_expired",
}
SYSTEMS = ("engine", "transmission", "suspension", "electrical", "cooling")
STATES = {"healthy": "Healthy", "monitoring": "Monitoring", "attention": "Requires attention",
          "critical": "Critical", "reported": "Reported", "under_review": "Under review",
          "resolved": "Resolved in record", "completed": "Work completed", "planned": "Planned",
          "scheduled": "Scheduled", "in_progress": "In progress", "deferred": "Deferred",
          "improving": "Improving", "stable": "Stable observation", "deteriorating": "Deteriorating",
          "insufficient_evidence": "Insufficient evidence"}
CATEGORIES = {"engine & powertrain", "transmission & drivetrain", "brakes", "electrical & electronics",
              "fuel & emissions", "body & interior", "cooling & hvac", "suspension & steering",
              "warning_light", "other", "observation"}


def evidence_anchor(car_id, evidence_id):
    # Page fragment only; never an authorization credential or media URL.
    return "care-evidence-" + sha256(f"{car_id}:{evidence_id}".encode()).hexdigest()[:20]


def _iso(value):
    return value.isoformat() if value is not None else None


def _state(value):
    return STATES.get(value, "Not established")


def _reason_key(reason):
    if reason in REASONS:
        return REASONS[reason]
    if isinstance(reason, str) and reason.endswith(" system signal(s) detected"):
        return "signals"
    return "unlinked"


def _catalog(car, ownership):
    """Only positively scoped, client-visible records; ambiguous records omitted."""
    events = VehicleEvent.query.filter_by(car_id=car.id, ownership_id=ownership.id,
                                         is_deleted=False, visibility="client").all()
    concerns = CarFault.query.filter_by(car_id=car.id, reported_by=ownership.user_id, source="client").all()
    concerns = {c.id: c for c in concerns if c.reported_at and ownership.start_date
                and utc_naive(c.reported_at) >= utc_naive(ownership.start_date)}
    assessments = {a.id: a for a in VehicleAssessment.query.join(Consultation).filter(
        VehicleAssessment.car_id == car.id, Consultation.car_id == car.id,
        Consultation.ownership_id == ownership.id, Consultation.client_id == ownership.user_id,
        VehicleAssessment.status == "finalized", VehicleAssessment.is_finalized.is_(True),
        VehicleAssessment.finalized_at.isnot(None), VehicleAssessment.finalized_by.isnot(None)).all()}
    plans = {p.id for p in TreatmentPlan.query.join(Consultation).filter(
        TreatmentPlan.car_id == car.id, Consultation.car_id == car.id,
        Consultation.ownership_id == ownership.id).all()}
    actions = {a.id: a for a in TreatmentAction.query.filter_by(car_id=car.id, visibility="client").all()
               if a.treatment_plan_id in plans}
    outcomes = {o.id: o for o in TreatmentOutcome.query.filter_by(car_id=car.id, visibility="client").all()
                if o.treatment_plan_id in plans and o.treatment_action_id in actions}
    catalog = {}

    def add(kind, row_id, title, finding, verification, *, observed=None, recorded=None,
            reviewed=None, system=None, subject=None):
        catalog[f"{kind}:{row_id}"] = {
            "category": kind, "title": title, "finding": finding, "verification": verification,
            "observed_at": _iso(observed), "recorded_at": _iso(recorded), "reviewed_at": _iso(reviewed),
            "system": system, "subject": subject,
            "source_label": {"assessment": "Professional assessment record", "concern": "Client report", "repair": "Treatment record", "outcome": "Professional outcome record", "monitoring": "Professional observation protocol", "review": "Professional health review", "event": "Vehicle care ledger", "document": "Accepted evidence record"}.get(kind, "Recorded source"),
        }

    for a in assessments.values():
        findings = "; ".join(f"{s.title()}: {_state(getattr(a, s + '_status'))}" for s in SYSTEMS)
        add("assessment", a.id, "Finalized professional assessment", findings,
            "Professional finding — not independent diagnostic verification",
            recorded=a.created_at, reviewed=a.finalized_at, subject=("assessment", a.id))
    for c in concerns.values():
        category = (c.category or "").lower()
        system = category.title() if category in CATEGORIES else None
        add("concern", c.id, (system + " concern") if system and category not in {"other", "observation"} else "Reported concern", _state(c.status),
            "Client-reported observation — not a diagnosis", observed=c.observed_at,
            recorded=c.reported_at, reviewed=c.reviewed_at if c.reviewed_by else None,
            system=system, subject=("reported_concern", c.id))
    for a in actions.values():
        add("repair", a.id, "Recorded repair or treatment activity", _state(a.status),
            "Recorded work — not proof of resolution", observed=a.completed_at or a.started_at, recorded=a.created_at,
            subject=("treatment_action", a.id))
    for o in outcomes.values():
        add("outcome", o.id, "Treatment outcome observation", _state(o.progression_direction),
            "Professionally recorded outcome" if o.provenance_kind in {"professional_observation", "reviewed_evidence"}
            else "Insufficient verification", observed=o.observed_at, recorded=o.created_at,
            subject=("treatment_outcome", o.id))
    for decision in ObservationDecision.query.filter_by(car_id=car.id, ownership_id=ownership.id).all():
        if decision.concern_id not in concerns:
            continue
        add("monitoring", decision.id, "Professional monitoring decision",
            {"planned": "Protocol defined", "monitoring": "Monitoring continues", "recurrence": "Recurrence recorded",
             "verified": "Protocol verification recorded", "escalated": "Professional escalation recorded"}.get(decision.state, "Not established"),
            "Recorded protocol decision — not overall health approval", recorded=decision.created_at,
            reviewed=decision.created_at if decision.state == "verified" else None)
        catalog[f"monitoring:{decision.id}"]["concern"] = decision.concern_id
    for review in VehicleHealthSnapshot.query.filter_by(car_id=car.id, ownership_id=ownership.id,
                                                          triggered_by="advisor_health_review").all():
        if review.reviewed_by_user_id:
            add("review", review.id, "Professional overall health review", {"healthy": "Stable", "attention": "Under Observation", "critical": "Critical Review Required"}.get(review.health_status, "Recorded status"),
                "Recorded professional health decision", reviewed=review.created_at)
    event_labels = {"service": "Maintenance record", "assessment.corrected": "Assessment correction",
                    "driver_behavior": "Recorded driving observation", "prediction": "Recorded predictive indicator",
                    **{s: "Recorded system signal" for s in ("engine", "suspension", "transmission", "brake", "electrical", "cooling", "body_repair")}}
    for e in events:
        if e.event_type in event_labels:
            add("event", e.id, event_labels[e.event_type], "Recorded information",
                "Recorded event — not independently verified", observed=e.occurred_at or e.event_date,
                recorded=e.recorded_at, system=e.event_type if e.event_type in SYSTEMS else None,
                subject=("vehicle_event", e.id))
    # Accepted documents are associated through an actual governed subject link
    # plus current-stewardship review and link events. They are not health inputs.
    reviews = {e.subject_id: e for e in sorted(events, key=lambda e: e.id)
               if e.event_type == "evidence.reviewed" and e.subject_type == "vehicle_evidence"}
    link_events = {e.data.get("link_id"): e for e in events
                   if e.event_type == "evidence.linked" and e.subject_type == "vehicle_evidence"
                   and isinstance(e.data, dict) and isinstance(e.data.get("link_id"), int)}
    subjects = {tuple(v["subject"]): k for k, v in catalog.items() if v["subject"]}
    now = datetime.utcnow()
    for link in EvidenceLink.query.filter_by(car_id=car.id).all():
        subject_key = subjects.get((link.subject_type, link.subject_id))
        event = link_events.get(link.id)
        review = reviews.get(link.evidence_id)
        if not subject_key or not event or event.subject_id != link.evidence_id or not review or review.new_state != "accepted":
            continue
        if link.relationship_type not in {"supports", "documents"}:
            continue
        row = VehicleEvidence.query.filter_by(id=link.evidence_id, car_id=car.id, visibility="client",
                    review_status="accepted", storage_state="available", deleted_at=None).first()
        if not row or not row.reviewed_at or not row.reviewed_by_user_id or not row.uploaded_at:
            continue
        if not ownership.start_date or utc_naive(row.uploaded_at) < utc_naive(ownership.start_date):
            continue
        if row.retention_until and utc_naive(row.retention_until) <= now:
            continue
        add("document", link.id, "Accepted supporting evidence",
            "Linked to the " + catalog[subject_key]["title"].lower(),
            "Accepted document or media — not proof of diagnosis",
            observed=row.captured_at, recorded=row.uploaded_at, reviewed=row.reviewed_at)
        catalog[f"document:{link.id}"]["linked_to"] = subject_key
        catalog[f"document:{link.id}"]["record_anchor"] = evidence_anchor(car.id, row.id)
    return catalog, actions, outcomes


def build_manifest(car, ownership, evidence, reasons, review):
    """Internal trace; uses exact engine references, never claims all records support health."""
    catalog, actions, _ = _catalog(car, ownership)
    refs = evidence["refs"]
    groups = {}
    # Use the actual outcome set evaluated by the canonical gate, including
    # undisclosable rows; only the authorized subset is ever projected.
    all_outcomes = TreatmentOutcome.query.filter_by(car_id=car.id).all()
    all_actions = {a.id: a for a in TreatmentAction.query.filter_by(car_id=car.id).all()}

    def group(key, reason):
        return groups.setdefault(key, {"key": key, "reason": reason, "references": [], "incomplete": False})

    def attach(key, source, relevance):
        target = groups[key]
        if source not in catalog:
            target["incomplete"] = True
            return
        if not any(r["source"] == source for r in target["references"]):
            target["references"].append({"source": source, "relevance": relevance})

    for reason in reasons:
        key = _reason_key(reason)
        group(key, "Recorded system signals require review" if key == "signals" else reason if key != "unlinked" else "Other recorded health consideration")
        if key == "assessment_findings" and refs["assessment"]:
            attach(key, f"assessment:{refs['assessment'][0]}", "Finding requires review")
        elif key == "concerns":
            for row in refs["concerns"]:
                if row[1] != "resolved":
                    attach(key, f"concern:{row[0]}", "Outstanding observation prevents reassurance")
        elif key in {"repair", "treatment"}:
            for row in refs["actions"]:
                action = all_actions.get(row[0])
                if key == "repair" and row[1] == "completed":
                    # A hidden outcome may also have influenced the gate; do not imply
                    # the visible subset is the complete set of professional findings.
                    if action and verified_action_outcome(action, all_outcomes):
                        continue
                    attach(key, f"repair:{row[0]}", "Work recorded; resolution not established")
                    for outcome in refs["outcomes"]:
                        if outcome[1] == row[0] and action and action.completed_at and outcome[4] and utc_naive(datetime.fromisoformat(outcome[4])) >= utc_naive(action.completed_at):
                            attach(key, f"outcome:{outcome[0]}", "Recorded outcome requiring review")
                elif key == "treatment" and row[1] in {"planned", "scheduled", "in_progress", "deferred"}:
                    attach(key, f"repair:{row[0]}", "Outstanding treatment")
        elif key in {"signals", "behavior", "prediction", "assessment_correction"}:
            kinds = {"signals": {"engine", "suspension", "transmission", "brake", "electrical", "cooling", "body_repair"},
                     "behavior": {"driver_behavior"}, "prediction": {"prediction"}, "assessment_correction": {"assessment.corrected"}}[key]
            for row in refs["events"]:
                if row[1] in kinds:
                    if key == "assessment_correction" and (not refs["assessment"] or not row[4]
                            or utc_naive(datetime.fromisoformat(row[4])) < utc_naive(datetime.fromisoformat(refs["assessment"][1]))):
                        continue
                    attach(key, f"event:{row[0]}", "Recorded information considered by health engine")
        elif key == "conflict":
            from services.evidence_conflicts import conflict_projection
            cases, _, _ = conflict_projection(car, ownership)
            for case in cases:
                if case["state"] == "reconciled":
                    continue
                for source in case["sources"]:
                    if source["visibility"] != "client":
                        groups[key]["incomplete"] = True
                        continue
                    parts = source["key"].split(":")
                    if parts[0] == "assessment":
                        attach(key, ":".join(parts[:2]), "Competing professional finding; reconciliation required")
                    elif parts[0] == "outcome":
                        attach(key, source["key"], "Competing treatment outcome; reconciliation required")
                    elif parts[0] == "action":
                        attach(key, "repair:" + parts[1], "Competing work record; reconciliation required")
                    else:
                        groups[key]["incomplete"] = True
        elif key == "monitoring":
            for p in evidence["protocols"]:
                if p["state"] == "verified":
                    continue
                decision = ObservationDecision.query.filter_by(car_id=car.id, ownership_id=ownership.id,
                    concern_id=p["concern_id"], version=p["version"]).first()
                if p["client_visible"]:
                    attach(key, f"concern:{p['concern_id']}", "Concern requiring monitoring")
                    if decision:
                        attach(key, f"monitoring:{decision.id}", "Recorded protocol; current verification remains outstanding")
                else:
                    groups[key]["incomplete"] = True
        elif key in {"review", "review_changed", "review_expired"}:
            if review:
                attach(key, f"review:{review.id}", "Previous recorded review; current requirements still apply")
            else:
                groups[key]["incomplete"] = True
        elif key == "unlinked":
            groups[key]["incomplete"] = True
    if refs["assessment"]:
        group("assessment_basis", "Professional assessment considered")
        attach("assessment_basis", f"assessment:{refs['assessment'][0]}", "Finalized assessment considered by the health engine")
    if "repair" not in groups:
        for row in refs["actions"]:
            action = actions.get(row[0])
            if row[1] == "completed" and action and verified_action_outcome(action, all_outcomes):
                group("repair_basis", "Recorded repair outcome considered")
                attach("repair_basis", f"repair:{row[0]}", "Completed work considered")
                applicable = [o for o in all_outcomes if o.treatment_action_id == action.id and o.treatment_plan_id == action.treatment_plan_id
                              and o.observed_at and utc_naive(o.observed_at) >= utc_naive(action.completed_at)]
                latest = max(utc_naive(o.observed_at) for o in applicable)
                for o in applicable:
                    if utc_naive(o.observed_at) == latest:
                        attach("repair_basis", f"outcome:{o.id}", "Subsequent professional resolution observation")
    service_refs = [row for row in refs["events"] if row[1] == "service"]
    if service_refs:
        group("maintenance_basis", "Recorded maintenance activity considered")
        for row in service_refs:
            attach("maintenance_basis", f"event:{row[0]}", "Maintenance record exists; coverage and repair resolution are not established by this alone")
    for protocol in evidence["protocols"]:
        if protocol["state"] != "verified":
            continue
        group("monitoring_basis", "Completed observation protocol considered")
        decision = ObservationDecision.query.filter_by(car_id=car.id, ownership_id=ownership.id,
            concern_id=protocol["concern_id"], version=protocol["version"]).first()
        if decision and protocol["client_visible"]:
            attach("monitoring_basis", f"monitoring:{decision.id}", "Verified concern-specific protocol; not overall health approval")
        else:
            groups["monitoring_basis"]["incomplete"] = True
    if not reasons and review:
        group("review_basis", "Recorded professional review considered")
        attach("review_basis", f"review:{review.id}", "Recorded professional health review")
    # Related accepted documents are shown separately from directly evaluated inputs.
    for value in groups.values():
        direct = {r["source"] for r in value["references"]}
        for source, record in catalog.items():
            if record.get("linked_to") in direct:
                value["references"].append({"source": source, "relevance": "Related accepted material; not directly evaluated by health engine"})
    used = {r["source"] for g in groups.values() for r in g["references"]}
    return {"version": 1, "groups": list(groups.values()),
            "records": {k: catalog[k] for k in used}}


def public_projection(manifest, *, catalog=None):
    """Render stored facts only after checking that their source remains disclosable."""
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        return {"groups": [], "incomplete": True, "legacy": True}
    result = []
    for group in manifest["groups"]:
        records = []
        incomplete = group["incomplete"]
        for ref in group["references"]:
            key = ref["source"]
            old = manifest["records"].get(key)
            if not old or (catalog is not None and key not in catalog):
                incomplete = True
                continue
            if catalog is not None and (old.get("linked_to") != catalog[key].get("linked_to") or (old["category"] == "document" and old.get("reviewed_at") != catalog[key].get("reviewed_at"))):
                incomplete = True
                continue
            record = {k: old[k] for k in ("category", "title", "finding", "verification", "observed_at",
                                            "recorded_at", "reviewed_at", "system")}
            record["source_label"] = old.get("source_label", "Recorded source")
            record["relevance"] = ref["relevance"]
            if catalog is None and old.get("record_anchor"):
                record["record_anchor"] = old["record_anchor"]
            records.append(record)
        result.append({"key": group.get("key", "unlinked"), "reason": group["reason"], "records": records, "incomplete": incomplete,
                       "missing": not records})
    return {"groups": result, "incomplete": any(g["incomplete"] for g in result), "legacy": False}


def _legacy_projection(snapshot, catalog):
    """Recover only the immutable fields actually frozen in old refs.

    Never add current document links, new outcome facts or current prose to an
    old review. Missing or unverifiable associations remain explicitly incomplete.
    """
    context = snapshot.evidence_context or {}
    refs = context.get("refs")
    if not isinstance(refs, dict):
        return public_projection(None)
    records = []
    assessment = refs.get("assessment")
    if isinstance(assessment, list) and len(assessment) >= 3:
        key = f"assessment:{assessment[0]}"
        original = catalog.get(key)
        if original and original["reviewed_at"] == assessment[1] and isinstance(assessment[2], list):
            try:
                recorded_before_review = utc_naive(datetime.fromisoformat(assessment[1])) <= utc_naive(snapshot.created_at)
            except (TypeError, ValueError):
                recorded_before_review = False
            if recorded_before_review:
                records.append({
                    "category": "assessment", "title": "Finalized professional assessment",
                    "finding": "; ".join(f"{system.title()}: {_state(state)}" for system, state in zip(SYSTEMS, assessment[2])),
                    "verification": "Recorded professional finding — not independent diagnostic verification",
                    "source_label": "Frozen historical assessment reference", "observed_at": None,
                    "recorded_at": None, "reviewed_at": assessment[1], "system": None,
                    "relevance": "Assessment reference preserved in the historical review",
                })
    projection = public_projection(None)
    if records:
        projection["groups"] = [{"key": "historical_assessment_reference", "reason": "Recorded historical assessment reference",
                                  "records": records, "incomplete": True, "missing": False}]
    return projection


def historical_projections(car, ownership):
    catalog, _, _ = _catalog(car, ownership)
    snapshots = VehicleHealthSnapshot.query.filter_by(car_id=car.id, ownership_id=ownership.id,
        triggered_by="advisor_health_review").order_by(VehicleHealthSnapshot.created_at.desc()).limit(20).all()
    return [{"status": {"healthy": "Stable", "attention": "Under Observation", "critical": "Critical Review Required"}.get(row.health_status, "Recorded status"),
             "recorded_at": _iso(row.created_at), "next_review_at": _iso(row.review_due_at),
             "trace": public_projection((row.evidence_context or {}).get("assessment_trace_manifest"), catalog=catalog)
            if (row.evidence_context or {}).get("assessment_trace_manifest") else _legacy_projection(row, catalog)}
            for row in snapshots]
