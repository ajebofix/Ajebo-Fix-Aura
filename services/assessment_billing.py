"""Consultation-scoped access to the native Billing ledger."""
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from flask import abort, current_app
from itsdangerous import BadSignature, URLSafeTimedSerializer

from extensions import db
from models import CarOwnership
from models_professional_assessment import ConsultationBillingReference
from services.billing_client_bridge import (
    advisor_billing_inventory, BillingBridgeUnavailable, signed_advisor_request,
)

CATEGORIES = ('parts', 'labour', 'subcontracted', 'logistics')
METHODS = ('Bank transfer', 'Cash', 'Card')


class FeeReviewRequired(Exception):
    """A safe, advisor-facing reason for stopping before recording a fee."""


def lagos_today():
    return datetime.now(timezone(timedelta(hours=1))).date()


def fee_context(consultation, advisor_id, reference):
    car = consultation.car
    vin = re.sub('[ -]', '', car.vin.upper())
    if not re.fullmatch('[A-Z0-9]{17}', vin):
        raise FeeReviewRequired('Check the 17-character VIN before opening Billing.')
    if consultation.status not in ('scheduled', 'in_progress', 'completed'):
        raise FeeReviewRequired('This consultation is no longer eligible for fee recording.')
    return dict(consultation_id=consultation.id, car_id=car.id, vin=vin,
                owner_user_id=consultation.client_id, ownership_id=consultation.ownership_id,
                advisor_user_id=advisor_id, invoice_id=reference.invoice_id if reference else None)


def fee_intent(context, payment, inventory):
    """Bind the displayed consultation, invoice and outstanding amount to the submit."""
    invoice = payment['invoice']
    if inventory['state'] != 'linked' or (context['invoice_id'] and not invoice):
        raise FeeReviewRequired('Billing could not verify the vehicle or its fee invoice. Reopen the workspace to retry.')
    total = balance = None
    if invoice:
        if (not invoice['native_created'] or not invoice['job_linked']
                or invoice['currency'] not in ('₦', 'NGN')
                or invoice['status'] not in ('issued', 'sent', 'partially_paid', 'overdue')):
            raise FeeReviewRequired('Review this invoice in Billing before recording a payment.')
        total = Decimal(invoice['amount'])
        balance = total - sum(Decimal(p['amount']) for p in inventory.get('payments', [])
                              if p['invoice_id'] == invoice['id'])
        if balance <= 0:
            raise FeeReviewRequired('No outstanding balance. Check the invoice in Billing.')
    return dict(context, expected_total=str(total) if total else None,
                expected_balance=str(balance) if balance else None)


def intent_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='assessment-fee-v1')


def payment_details(form, intent):
    try:
        original = intent_signer().loads(form.get('intent', ''), max_age=1800)
    except BadSignature:
        original = None
    if original != intent:
        raise FeeReviewRequired('This workspace has changed or expired. Check the latest balance before submitting.')
    if form.get('confirmed') != 'yes':
        raise FeeReviewRequired('Confirm that you received this payment.')
    amount = form.get('amount', '').strip()
    if not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,2})?', amount) or Decimal(amount) <= 0:
        raise FeeReviewRequired('Enter a positive amount with up to two decimal places.')
    if intent['expected_balance'] and Decimal(amount) > Decimal(intent['expected_balance']):
        raise FeeReviewRequired('The amount exceeds the remaining balance.')
    try:
        paid_on = date.fromisoformat(form.get('paid_on', ''))
        if paid_on > lagos_today() or paid_on.year < 1900:
            raise ValueError
    except ValueError:
        raise FeeReviewRequired('Choose a valid payment date up to today.') from None
    method = form.get('method')
    transaction = form.get('transaction', '').strip()
    if method not in METHODS or len(transaction) > 100 or not (transaction or ' ').isprintable():
        raise FeeReviewRequired('Check the payment method and transaction reference.')
    return dict(amount=amount, paid_on=paid_on.isoformat(), method=method, transaction=transaction)


def submit_fee_action(consultation, ownership, context, *, details=None):
    """Only the native RPC can create financial records. Opening also recovers lost replies."""
    if details is None:
        car, owner = consultation.car, ownership.user
        payload = dict(context, action='open_assessment', name=owner.name or '',
                       phone=owner.phone_number, make=car.brand, model=car.model,
                       year=str(car.year or ''), plate=ownership.plate_number or '')
    else:
        payload = dict(context, action='record_assessment', **details)
    result = signed_advisor_request(payload)
    reasons = {
        'mapping_conflict': 'Billing found conflicting vehicle or client details. Review the VIN and current owner before continuing.',
        'invoice_conflict': 'The invoice or balance has changed. Reopen the workspace and check the payment status.',
        'duplicate': 'That transaction reference already exists in Billing. Check the original payment.',
        'staff_unlinked': 'Your advisor account needs Billing access. Contact the Billing administrator.',
        'total_mismatch': 'Billing could not match the invoice total including tax. Review the amount in Billing.',
    }
    if result.get('state') in reasons:
        raise FeeReviewRequired(reasons[result['state']])
    expected = 'recorded' if details else 'ready'
    if result.get('state') != expected or result.get('consultation_id') != consultation.id:
        raise BillingBridgeUnavailable()
    if result.get('invoice_id') is None and not details and not context['invoice_id']:
        return
    try:
        invoice_id = str(UUID(result['invoice_id']))
        if details:
            UUID(result['payment_id'])
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise BillingBridgeUnavailable() from exc
    if context['invoice_id']:
        if invoice_id != context['invoice_id']:
            raise BillingBridgeUnavailable()
    else:
        db.session.add(ConsultationBillingReference(
            consultation_id=consultation.id, invoice_id=invoice_id, linked_by=context['advisor_user_id']))


def current_ownership(consultation, *, lock=False):
    query = CarOwnership.query.filter_by(car_id=consultation.car_id, is_active=True)
    ownerships = (query.with_for_update() if lock else query).all()
    if len(ownerships) != 1 or ownerships[0].id != consultation.ownership_id or ownerships[0].user_id != consultation.client_id:
        return None
    owner = ownerships[0].user
    if not owner or owner.role != 'user' or not owner.is_active:
        return None
    return ownerships[0]


def consultation_inventory(consultation, advisor_id, reference=None):
    if not current_ownership(consultation):
        return {'state': 'not_linked', 'documents': [], 'payments': []}
    try:
        return advisor_billing_inventory(car_id=consultation.car_id, owner_user_id=consultation.client_id,
                                         advisor_user_id=advisor_id, vin=consultation.car.vin,
                                         **({'invoice_id': reference.invoice_id} if reference else {}))
    except BillingBridgeUnavailable:
        return {'state': 'unavailable', 'documents': [], 'payments': []}


def derive_assessment_payment(reference, inventory):
    """Do not infer payment from scheduling, a manual checkbox or invoice existence."""
    if inventory.get('state') != 'linked':
        return {'state': 'unverified', 'invoice': None, 'receipts': []}
    if reference is None:
        return {'state': 'invoice_not_linked', 'invoice': None, 'receipts': []}
    invoice = next((doc for doc in inventory['documents'] if doc['id'] == reference.invoice_id and doc['kind'] == 'invoice'), None)
    if not invoice:
        return {'state': 'unverified', 'invoice': None, 'receipts': []}
    payments = [p for p in inventory.get('payments', []) if p.get('invoice_id') == invoice['id']]
    ids = [p.get("id") for p in payments if p.get("id")]
    if len(ids) != len(set(ids)):
        return {'state': 'unverified', 'invoice': invoice, 'receipts': []}
    total = Decimal(invoice['amount'])
    settled = sum((Decimal(p['amount']) for p in payments), Decimal('0'))
    receipts = [p['receipt_document_id'] for p in payments if p.get('has_receipt') and p.get('receipt_document_id')]
    confirmed = invoice['status'] == 'paid' and total > 0 and settled >= total
    return {'state': 'confirmed' if confirmed else 'pending', 'invoice': invoice, 'receipts': receipts}


def verified_document(inventory, document_id, kind):
    try:
        document_id = str(UUID(document_id))
    except (ValueError, TypeError, AttributeError):
        abort(400)
    if inventory.get('state') != 'linked':
        abort(503, 'Billing mapping unavailable; no change recorded.')
    document = next((d for d in inventory['documents'] if d['id'] == document_id and d['kind'] == kind and d.get('native_created')), None)
    if not document:
        abort(400, 'Native Billing document not available for this owner and vehicle.')
    return document
