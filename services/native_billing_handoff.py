"""Advisor-only bridge into the native Billing application.

Aura owns identity and technical findings. Billing owns jobs and financial
documents. The signed service call performs idempotent native provisioning.
"""
import os
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode, urlsplit
from uuid import UUID
from flask import abort, make_response, render_template

from services.billing_client_bridge import BillingBridgeUnavailable, signed_advisor_request
from models_professional_assessment import AssessmentFinding, AssessmentEntry, ConsultationBillingReference, AssessmentEstimateReference
from extensions import db

BILLING_URL = "https://ajebo-fix-billing.vercel.app/"
CATEGORY = {"Parts": "parts", "Labour": "labour", "Subcontracted services": "subcontracted", "Logistics": "logistics"}


def enabled():
    return os.getenv("AURA_NATIVE_BILLING_HANDOFF_ENABLED", "").lower() == "true"


def identity_payload(owner, advisor_id, ownership=None):
    if owner.role != "user" or not owner.is_active:
        raise BillingBridgeUnavailable("Client is not eligible")
    payload = dict(action="sync_client", owner_user_id=owner.id, advisor_user_id=advisor_id,
                   name=owner.name or "", phone=owner.phone_number or "", email=owner.email or "")
    if ownership:
        car = ownership.car
        if not ownership.is_active or ownership.user_id != owner.id:
            raise BillingBridgeUnavailable("Vehicle ownership changed")
        payload.update(action="sync_vehicle", car_id=car.id, ownership_id=ownership.id,
                       vin=(car.vin or "").upper().strip(), make=car.brand, model=car.model,
                       year=str(car.year or ""), color=car.color or "", plate=ownership.plate_number or "")
    return payload


def _uuid(value):
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise BillingBridgeUnavailable("Invalid Billing identity") from exc


def _result(payload):
    result = signed_advisor_request(payload)
    if result.get("state") != "ready":
        raise BillingBridgeUnavailable("Billing needs review: " + {
            "mapping_conflict": "client or VIN conflicts with an existing account",
            "staff_unlinked": "staff account is not paired",
            "invoice_conflict": "document reference conflict",
            "invoice_review_required": "an existing invoice needs to be identified",
        }.get(result.get("state"), "handoff unavailable"))
    if result.get("owner_user_id") != payload["owner_user_id"]:
        raise BillingBridgeUnavailable("Billing owner mismatch")
    result["client_id"] = _uuid(result.get("client_id"))
    if payload.get("car_id"):
        if result.get("car_id") != payload["car_id"]:
            raise BillingBridgeUnavailable("Billing vehicle mismatch")
        result["vehicle_id"] = _uuid(result.get("vehicle_id"))
    return result


def sync_identity(owner, advisor_id, ownership=None):
    return _result(identity_payload(owner, advisor_id, ownership))


def repair_scope(assessment):
    if not assessment or assessment.status not in ("draft", "finalized"):
        raise BillingBridgeUnavailable("Open an existing professional assessment before preparing a repair estimate.")
    findings = {str(f.id): f for f in AssessmentFinding.query.filter_by(
        assessment_id=assessment.id, visibility="client", disclosure_confirmed=True).order_by(AssessmentFinding.id).all()
        if f.recommendation}
    rows = AssessmentEntry.query.filter_by(assessment_id=assessment.id, kind="protocol").order_by(AssessmentEntry.id).all()
    groups = {}
    for row in rows:
        if not row.key.startswith("handoff-"):
            continue
        item = row.payload
        finding_id = item.get("Finding")
        description = item.get("Description", "").strip()
        cat = CATEGORY.get(item.get("Category"))
        # Only explicitly client-disclosed recommendations are eligible; handoff notes
        # are internal, so use the actual approved recommendation, not raw private notes.
        finding = findings.get(finding_id)
        if not finding or not cat or not description:
            continue
        try:
            qty = Decimal(item.get("Quantity") or "1")
            if not qty.is_finite() or qty <= 0 or qty > 10000:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            raise BillingBridgeUnavailable("Check the estimate item's quantity.")
        option = item.get("Treatment option") or "A"
        if option not in ("A", "B", "C"):
            raise BillingBridgeUnavailable("Check the estimate treatment option.")
        if len(finding.recommendation) > 500:
            raise BillingBridgeUnavailable("A recommendation exceeds Billing item length. Review the scope.")
        groups.setdefault(option, []).append(dict(key=row.key, category=cat, description=finding.recommendation,
                                                   qty=float(qty), unit_price=0))
    # Categories and quantities are only taken from explicitly saved commercial
    # scope. Keep unpriced alternatives separate. No diagnosis or price guessed.
    # Checkpoint observations belong to a separate clinical workspace. Only
    # explicitly reviewed client wording is copied as context, not a repair
    # recommendation, diagnosis, price or automatic estimate line item.
    from services.assessment_protocol import safe_summary
    protocol = safe_summary(assessment.id) or {}
    summaries = [f"{line['label']}: {line['text']}" for line in protocol.get('lines', [])]
    parts = []
    if summaries:
        parts.append("Reviewed inspection observations (not approved repairs):\n" + "\n".join(summaries))
    if findings:
        parts.append("Proposed technical recommendations:\n" + "\n".join(f.recommendation for f in findings.values()))
    scope = "\n\n".join(parts)
    if not scope or len(scope) > 12000 or sum(map(len, groups.values())) > 20:
        raise BillingBridgeUnavailable("Review the client-disclosed estimate scope before opening Billing.")
    options = [dict(key=option, title="Treatment option "+option, items=items) for option,items in sorted(groups.items())]
    if not options:
        options = [dict(key="A", title="Proposed repair scope", items=[])]
    return scope, options


def open_consultation(consultation, ownership, advisor_id, purpose):
    payload = identity_payload(ownership.user, advisor_id, ownership)
    payload.update(action="open_native_billing", consultation_id=consultation.id, purpose=purpose)
    if purpose == "assessment_fee":
        ref = db.session.get(ConsultationBillingReference, consultation.id)
        payload["invoice_id"] = ref.invoice_id if ref else None
    elif purpose == "repair_estimate":
        payload["scope"], payload["options"] = repair_scope(consultation.assessment)
        estimate_ids = {r.estimate_id for r in AssessmentEstimateReference.query.filter_by(
            assessment_id=consultation.assessment.id).all()}
        if len(estimate_ids)>1:
            raise BillingBridgeUnavailable("Several estimates are already associated with this assessment. Review the existing alternatives in Billing.")
        if estimate_ids:
            payload["estimate_id"] = next(iter(estimate_ids))
    else:
        raise BillingBridgeUnavailable("Unsupported Billing action")
    result = _result(payload)
    if result.get("consultation_id") != consultation.id:
        raise BillingBridgeUnavailable("Billing consultation mismatch")
    if result.get("document_id"):
        doc_id = _uuid(result["document_id"])
        if purpose == "assessment_fee":
            if ref and ref.invoice_id != doc_id:
                raise BillingBridgeUnavailable("Billing returned a different fee invoice")
            if not ref:
                db.session.add(ConsultationBillingReference(consultation_id=consultation.id,
                                                            invoice_id=doc_id, linked_by=advisor_id))
        target = ("document", doc_id)
    else:
        target = ("job", _uuid(result.get("job_id")))
    return BILLING_URL + "?" + urlencode({"aura_open": target[0], "id": target[1]})


def navigation_response(target):
    """Complete a same-origin POST, then navigate without relaxing form-action CSP."""
    url = urlsplit(target)
    if (url.scheme, url.netloc, url.path) != ("https", "ajebo-fix-billing.vercel.app", "/"):
        abort(400)
    response = make_response(render_template("billing/native_redirect.html", target=target))
    response.headers["Cache-Control"] = "private, no-store"
    return response


def vehicle_link(result):
    return BILLING_URL + "?" + urlencode({"aura_open": "vehicle", "id": result["vehicle_id"],
                                            "client": result["client_id"]})


def enqueue_identity(owner, ownership=None):
    """Persist intent in the same transaction as the original Aura record."""
    from models_professional_assessment import BillingIdentitySync
    from datetime import datetime
    if not enabled() or owner.role != "user":
        return None
    key = f"owner:{owner.id}" if ownership is None else f"ownership:{ownership.id}"
    row = db.session.get(BillingIdentitySync, key)
    if row is None:
        row = BillingIdentitySync(key=key, owner_user_id=owner.id, ownership_id=ownership.id if ownership else None)
        db.session.add(row)
    else:
        row.state = "pending"
        row.next_attempt_at = datetime.utcnow()
    return key


def attempt_pending(advisor_id, key=None, limit=2):
    """Best-effort retry from an authorized advisor request, no extra Railway worker.

    Advisory identity is checked by Billing again. A failed call never rolls
    back an already-created client or vehicle. Retry with bounded backoff.
    """
    from datetime import datetime, timedelta
    from models import User, CarOwnership
    from models_professional_assessment import BillingIdentitySync
    if not enabled():
        return True
    actor = db.session.get(User, advisor_id)
    if not actor or not actor.is_active or actor.role != "admin":
        return False
    query = BillingIdentitySync.query.filter_by(state="pending").filter(BillingIdentitySync.next_attempt_at <= datetime.utcnow())
    if key:
        query = query.filter_by(key=key)
    rows = query.order_by(BillingIdentitySync.next_attempt_at).with_for_update(skip_locked=True).limit(limit).all()
    ok = True
    for row in rows:
        owner = db.session.get(User, row.owner_user_id)
        ownership = db.session.get(CarOwnership, row.ownership_id) if row.ownership_id else None
        if not owner or not owner.is_active or owner.role != "user" or (
                row.ownership_id and (not ownership or not ownership.is_active or ownership.user_id != owner.id)):
            row.state = "review"
            ok = False
            continue
        # Self-service clients are synced only once verified; assisted clients are
        # explicitly created by the business, so a not-yet-activated invitation is OK.
        if not owner.email_verified_at:
            from models import ClientInvitation
            if not ClientInvitation.query.filter_by(user_id=owner.id).first():
                row.next_attempt_at = datetime.utcnow() + timedelta(hours=1)
                ok = False
                continue
        try:
            sync_identity(owner, advisor_id, ownership)
            row.state = "synced"
        except BillingBridgeUnavailable:
            ok = False
            row.attempts += 1
            row.next_attempt_at = datetime.utcnow() + timedelta(minutes=min(60, 2 ** min(row.attempts, 6)))
    db.session.commit()
    return ok
