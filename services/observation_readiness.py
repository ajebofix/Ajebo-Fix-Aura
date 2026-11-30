"""Explain the existing evidence gate without introducing a second status engine."""
from services.health_evidence import review_freshness


RULES = (
    ("assessment", "Initial professional assessment", "No finalized professional assessment is recorded.", "Arrange an appropriate baseline professional assessment."),
    ("findings", "Assessment findings reviewed", "The finalized assessment contains findings requiring review.", "Obtain appropriate verification of the affected systems."),
    ("correction", "Assessment corrections reconciled", "Assessment corrections require a reconciled professional assessment.", "Review the assessment correction and document a reconciled assessment."),
    ("concerns", "Reported concerns resolved", "Reported concerns remain unresolved.", "Have the outstanding reported concerns professionally reviewed."),
    ("repair", "Post-repair outcome verified", "Post-repair outcome verification remains outstanding.", "Obtain documented post-repair verification appropriate to the original fault."),
    ("treatment", "Outstanding treatment reviewed", "Recorded treatment actions remain open.", "Review outstanding treatment actions with the advisor."),
    ("conflict", "Conflicting findings reconciled", "Conflicting or recurring evidence requires professional reconciliation.", "Reconcile competing evidence with an authorized advisor."),
    ("monitoring", "Observation protocol verified", "Observation protocol verification remains outstanding.", "Review the monitoring requirements and provide actual operating evidence."),
)


def exit_readiness(*, evidence, review, now, candidate_status, has_service, has_mileage):
    blockers = set(evidence["blockers"])
    items = []
    actions = []

    def add(key, label, state, action=None):
        items.append({"key": key, "label": label, "state": state, "action": action})
        if state == "outstanding" and action:
            actions.append(action)

    if evidence["critical"] or candidate_status == "critical":
        add("safety", "Critical finding requires professional review", "outstanding",
            "Obtain immediate professional review; do not rely on routine operating monitoring.")
    if not has_service:
        add("maintenance", "Maintenance history incomplete", "context_gap",
            "Supply available maintenance records; review missing history in the baseline assessment.")
    else:
        add("maintenance", "Maintenance history on record (coverage not established)", "recorded")
    if not has_mileage:
        add("mileage", "Mileage not recorded", "context_gap", "Provide a documented odometer reading.")
    for key, label, blocker, action in RULES:
        if blocker in blockers:
            add(key, label, "outstanding", action)
        elif key == "assessment":
            add(key, label, "recorded")
        elif key == "monitoring":
            add(key, label, "satisfied" if evidence["protocols"] else "not_applicable")
        elif key == "repair":
            completed = any(r[1] == "completed" for r in evidence["refs"]["actions"])
            add(key, label, "satisfied" if completed else "not_applicable")
        else:
            add(key, label, "no_outstanding_record")
    known = {r[2] for r in RULES}
    for blocker in sorted(blockers - known):
        add("other", blocker, "outstanding", "Request professional review of the outstanding finding.")
    if candidate_status == "attention" and not blockers:
        add("legacy_signals", "Other recorded monitoring indicators", "outstanding",
            "Review the remaining recorded monitoring indicators with the advisor.")
    approved = bool(review and review.reviewed_by_user_id and review.health_status == "healthy"
                    and (review.evidence_context or {}).get("token") == evidence["token"]
                    and review_freshness(review.review_due_at, now) == "within_review_window")
    add("overall_review", "Current evidence-bound overall health review",
        "satisfied" if approved and candidate_status == "healthy" else "outstanding",
        None if approved and candidate_status == "healthy" else "Arrange a professional overall health review after outstanding evidence is addressed.")
    protocols = [{k: p[k] for k in ("state", "started_at", "review_due_at", "review_due",
                                    "minimum_km", "minimum_hours", "verified_at")}
                 for p in evidence["protocols"] if p["client_visible"]]
    return {"requirements": items, "protocols": protocols,
            "ready_for_health_review": candidate_status == "healthy",
            "stable_supported": approved and candidate_status == "healthy",
            "next_action": actions[0] if actions else None}
