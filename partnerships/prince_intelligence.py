"""Read-only bridge to Aura intelligence for already-authorized Prince jobs.

No external provider, global Aura Car/VehicleEvent record or customer transfer.
Only exact DTCs from diagnostic entries and review-backed evidence are used.
"""
import re
from types import SimpleNamespace

from intelligence.dtc_decoder import DTCDecoderService
from rina.logic import interpret_event

_CODE = re.compile(r"(?<![A-Z0-9])[PBCU][0-3][0-9A-F]{3}(?![A-Z0-9])", re.I)


def summarize_job_intelligence(records, manufacturer, *, reported_concern=False, limit_reached=False):
    counts = {
        "recorded": len(records), "confirmed_work": 0, "pending_review": 0,
        "unresolved": 0, "diagnostic_findings": 0,
    }
    codes = {}
    entries = []
    for entry, review in records:
        decision = review.decision if review else "pending_review"
        category = entry.category
        cleared_work = (category == "reported_work" and decision == "work_confirmed"
                        and review.basis in {"direct_inspection", "documented_evidence", "technician_demonstration"})
        unresolved = (category in {"temporary_intervention", "outstanding_concern", "next_action"}
                      or decision in {"needs_evidence", "not_confirmed"}
                      or (category == "reported_work" and not cleared_work))
        counts["confirmed_work"] += int(cleared_work)
        counts["pending_review"] += int(review is None)
        counts["unresolved"] += int(unresolved)
        if category == "diagnostic_finding":
            counts["diagnostic_findings"] += 1
            for match in _CODE.finditer(entry.body or ""):
                code = match.group().upper()
                if code not in codes and len(codes) >= 30:
                    continue
                codes.setdefault(code, set()).add(entry.id)
        entries.append({"id": entry.id, "category": category, "decision": decision,
                        "confirmed_work": cleared_work, "unresolved": unresolved})
    definitions = []
    for code, sources in sorted(codes.items()):
        definition = DTCDecoderService.find_definition(code=code, manufacturer=manufacturer)
        # Never present unverified or demo/provider guesses as authoritative knowledge.
        verified = bool(definition and definition.last_verified_at and
                        "mock" not in (definition.source or "").lower() and
                        "demo" not in (definition.source or "").lower())
        definitions.append({"code": code, "sources": sorted(sources),
            "description": definition.description if verified else None,
            "manufacturer": definition.manufacturer if verified else None,
            "source": definition.source if verified else None})
    insights = []
    if reported_concern or any(e["category"] == "customer_complaint" for e in entries):
        insights.append(interpret_event(SimpleNamespace(event_type="reported_concern",
            title="Customer-reported concern"))["message"])
    if counts["confirmed_work"]:
        insights.append(interpret_event(SimpleNamespace(event_type="treatment_record",
            title="Principal-confirmed workshop activity"))["message"])
    if counts["pending_review"]:
        insights.append("Review pending entries and record their supporting evidence.")
    if counts["unresolved"]:
        insights.append("Review outstanding concerns, temporary interventions and follow-up actions before closure.")
    if not records:
        insights.append("Record actual observations and diagnostic evidence before drawing conclusions.")
    return {"counts": counts, "entries": entries, "definitions": definitions, "insights": insights,
            "limit_reached": limit_reached}
