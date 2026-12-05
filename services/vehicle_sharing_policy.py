"""F13 disclosure policy foundation. No external access endpoint is registered here.

F12 remains the only assessment trace engine. This module transforms its
trusted structured output, not arbitrary owner-supplied dictionaries.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
import secrets

PURPOSES = {"mechanic": "Mechanic / Automotive professional", "buyer": "Prospective buyer"}
EXPIRY_HOURS = frozenset({24, 168, 720})
STATUS_LABELS = {"healthy": "Stable", "attention": "Under Observation",
                 "critical": "Critical Review Required"}
FRESHNESS = {"unknown": "Review not scheduled", "review_required": "Review required",
             "within_review_window": "Within documented review window"}
RECORD_CATEGORIES = frozenset({"assessment", "concern", "repair", "outcome",
                               "monitoring", "review", "event"})
RECORD_FIELDS = ("category", "title", "finding", "verification", "observed_at",
                 "recorded_at", "reviewed_at", "system", "source_label", "relevance")
LIMITATIONS = (
    "Partial record limited to authorized, traceable records in the current ownership period.",
    "Recorded findings are not live diagnostics, independent lifetime verification or a roadworthiness guarantee.",
    "A completed repair or accepted document does not establish resolution.",
    "Private information, supporting files and unrelated records are excluded.",
    "Revocation cannot retrieve information already copied by a recipient.",
)
VERSION = 1


def utc_naive(value):
    if not isinstance(value, datetime):
        raise ValueError("Expected datetime")
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def expiration_at(now, hours):
    if type(hours) is not int or hours not in EXPIRY_HOURS:
        raise ValueError("Unsupported access duration")
    return utc_naive(now) + timedelta(hours=hours)


def issue_secret():
    """Return a one-time display credential and its non-reversible digest."""
    secret = secrets.token_urlsafe(32)
    return secret, secret_digest(secret)


def secret_digest(secret):
    if not isinstance(secret, str) or len(secret) != 43:
        raise ValueError("Invalid sharing credential")
    if any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in secret):
        raise ValueError("Invalid sharing credential")
    return sha256(secret.encode("ascii")).hexdigest()


def matches_secret(secret, digest):
    try:
        return isinstance(digest, str) and hmac.compare_digest(secret_digest(secret), digest)
    except ValueError:
        return False


def disclosure_projection(car, health, purpose):
    """Allowlist from canonical vehicle fields and the F12 public projection.

    No owner selection can omit a reason group or adverse structured finding.
    Never serialize ORM objects, internal manifests, raw notes or anchors.
    """
    if purpose not in PURPOSES:
        raise ValueError("Unsupported sharing purpose")
    trace = health.get("assessment_trace")
    if not isinstance(trace, dict) or not isinstance(trace.get("groups"), list):
        raise ValueError("F12 evidence trace unavailable")
    groups = []
    withheld = False
    for group in trace["groups"]:
        records = []
        omitted = False
        for record in group["records"]:
            if record.get("category") not in RECORD_CATEGORIES:
                omitted = True
                continue
            safe = {key: record.get(key) for key in RECORD_FIELDS}
            if any(v is not None and not isinstance(v, str) for v in safe.values()):
                raise ValueError("Unexpected F12 record shape")
            records.append(safe)
        if not isinstance(group.get("reason"), str) or not isinstance(group.get("key"), str):
            raise ValueError("Unexpected F12 reason shape")
        withheld = withheld or omitted
        groups.append({"key": group["key"], "reason": group["reason"], "records": records,
                       "incomplete": bool(group.get("incomplete") or omitted),
                       "missing": not records})
    status = STATUS_LABELS.get(health.get("health_status"), "Not established")
    vin = car.vin or ""
    mileage = car.current_mileage
    return {
        "version": VERSION,
        "purpose": purpose,
        "vehicle": {"brand": car.brand, "model": car.model, "year": car.year,
                    "vin_suffix": vin[-4:] if len(vin) > 4 else None,
                    "recorded_mileage_km": mileage if type(mileage) is int and mileage >= 0 else None,
                    "mileage_verification": "Recorded reading; independent verification not established"},
        "assessment": {"status": status, "assessment_date": health.get("last_assessed_at"),
                       "review_date": health.get("last_reviewed_at"),
                       "next_review_date": health.get("next_review_at"),
                       "freshness": FRESHNESS.get(health.get("evidence_freshness"), "Review not scheduled"),
                       "groups": groups,
                       "incomplete": bool(trace.get("incomplete") or trace.get("legacy") or
                                          withheld or not groups or any(g["incomplete"] for g in groups))},
        "limitations": list(LIMITATIONS),
    }


def snapshot_digest(projection):
    """Digest of the exact versioned disclosure, excluding issuance timestamps."""
    return sha256(json.dumps(projection, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def grant_state(*, now, expires_at, revoked_at, ownership_id, owner_id,
                active_ownerships, recipient_id, recipient_active, recipient_verified,
                stored_digest, current_digest):
    """Pure lifecycle policy; persistence and transactional enforcement follow.

    active_ownerships is the complete current set of (ownership_id, user_id)
    for this grant's canonical vehicle, never a caller-selected relationship.
    """
    if revoked_at is not None:
        return "revoked"
    if utc_naive(now) >= utc_naive(expires_at):
        return "expired"
    if list(active_ownerships) != [(ownership_id, owner_id)]:
        return "invalidated"
    if not recipient_id or not recipient_active or not recipient_verified:
        return "invalidated"
    if not isinstance(stored_digest, str) or not isinstance(current_digest, str):
        return "superseded"
    if not hmac.compare_digest(stored_digest, current_digest):
        return "superseded"
    return "active"
