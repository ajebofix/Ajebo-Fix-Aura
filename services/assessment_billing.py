"""Read-only Billing verification and technical references; no financial writes."""
from decimal import Decimal
from flask import abort
from models import CarOwnership
from services.billing_client_bridge import advisor_billing_inventory, BillingBridgeUnavailable

CATEGORIES = ('parts', 'labour', 'subcontracted', 'logistics')


def consultation_inventory(consultation, advisor_id):
    ownerships = CarOwnership.query.filter_by(car_id=consultation.car_id, is_active=True).all()
    if len(ownerships) != 1 or ownerships[0].id != consultation.ownership_id or ownerships[0].user_id != consultation.client_id:
        return {'state': 'not_linked', 'documents': [], 'payments': []}
    try:
        return advisor_billing_inventory(car_id=consultation.car_id, owner_user_id=consultation.client_id,
                                         advisor_user_id=advisor_id, vin=consultation.car.vin)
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
    from uuid import UUID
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
