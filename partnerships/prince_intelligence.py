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


def summarize_vehicle_history(jobs, records, *, closure_by_job=None, mileage_allowed=False,
                              history_truncated=False, entries_truncated=False):
    """Evidence-led longitudinal projection, never an asserted current fault or health score."""
    closure_by_job = closure_by_job or {}
    by_job = {job.id: [] for job in jobs}
    for entry, review in records:
        if entry.job_id in by_job:
            by_job[entry.job_id].append((entry, review))
    codes = {}
    visits = []
    mileage = []
    for job in jobs:
        counts = {"confirmed_work": 0, "pending_review": 0, "follow_up": 0}
        for entry, review in by_job[job.id]:
            decision = review.decision if review else None
            confirmed = (entry.category == "reported_work" and decision == "work_confirmed"
                         and review.basis in {"direct_inspection", "documented_evidence", "technician_demonstration"})
            counts["confirmed_work"] += int(confirmed)
            counts["pending_review"] += int(review is None)
            counts["follow_up"] += int(entry.category in {"outstanding_concern", "temporary_intervention", "next_action"}
                                      or decision in {"needs_evidence", "not_confirmed"}
                                      or (entry.category == "reported_work" and not confirmed))
            if entry.category == "diagnostic_finding":
                for code in {m.group().upper() for m in _CODE.finditer(entry.body or "")}:
                    codes.setdefault(code, set()).add(job.id)
        if mileage_allowed and job.visit_odometer_km is not None and job.visit_notice_version == "prince-vehicle-details-v1":
            mileage.append({"job_id": job.id, "km": job.visit_odometer_km, "date": job.created_at})
        visits.append({"id": job.id, "date": job.created_at, "status": job.status,
                       "counts": counts, "reported_concern": bool(job.reported_concern),
                       "closure": closure_by_job.get(job.id)})
    recurring = [{"code": code, "job_ids": sorted(ids)} for code, ids in sorted(codes.items()) if len(ids) > 1]
    mileage_decrease = any(new["km"] < old["km"] for old, new in zip(mileage, mileage[1:]))
    return {
        "visits": list(reversed(visits)), "recurring": recurring[:100],
        "recurring_truncated": len(recurring) > 100, "mileage": list(reversed(mileage)),
        "mileage_decrease": mileage_decrease,
        "history_truncated": history_truncated, "entries_truncated": entries_truncated,
        "follow_up": sum(v["counts"]["follow_up"] for v in visits),
        "pending_review": sum(v["counts"]["pending_review"] for v in visits),
        "confirmed_work": sum(v["counts"]["confirmed_work"] for v in visits),
    }


def handoff_readiness(vehicle, customer, history, *, vehicle_details_allowed=False):
    """Review-only prerequisites. A syntactically valid VIN is NOT identity verification."""
    vin_present = bool(vehicle_details_allowed and re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", (vehicle.vin or "").upper())
                       and vehicle.details_notice_version == "prince-vehicle-details-v1")
    closed_jobs = [v["id"] for v in history["visits"] if v["status"] == "closed"
                   and v["closure"] and v["counts"]["confirmed_work"] and not v["counts"]["pending_review"]]
    return {
        "vin_present": vin_present, "participation_confirmed": customer.participation_confirmed,
        "reviewed_closed_jobs": closed_jobs if not history["entries_truncated"] else [],
        "identity_verified": False, "owner_sharing_authorized": False,
        "destination_connected": False, "transfer_allowed": False,
    }
