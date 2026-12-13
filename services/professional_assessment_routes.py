"""Professional field findings; no new media store or financial ledger."""
from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import login_required, current_user

from extensions import db
from models import VehicleAssessment
from models_professional_assessment import AssessmentFinding
from evidence.models import VehicleEvidence
from evidence.stewardship import current_stewardship_allows
from security.access import resolve_vehicle_authority
from services.assessment_systems import SYSTEMS, BODY_AREAS, FINDING_TYPES, EVIDENCE_KINDS, STATES, system_states

professional_assessment_bp = Blueprint('professional_assessment', __name__)


@professional_assessment_bp.route('/admin/assessments/<int:assessment_id>/findings', methods=['GET', 'POST'])
@login_required
def findings(assessment_id):
    assessment = VehicleAssessment.query.filter_by(id=assessment_id).with_for_update().first_or_404()
    if resolve_vehicle_authority(current_user.id, assessment.car_id) != 'advisor':
        abort(403)
    if request.method == 'POST':
        if assessment.is_finalized or assessment.status != 'draft' or assessment.consultation.status != 'in_progress':
            abort(409)
        form = request.form
        system, classification, kind = (form.get(k, '') for k in ('system', 'classification', 'evidence_kind'))
        area = form.get('body_area') or None
        statement = form.get('statement', '').strip()
        provider = form.get('provider', 'ajebo_fix')
        priority = form.get('priority', 'investigation')
        visibility = 'client' if form.get('disclosure_confirmed') == 'yes' else 'advisor'
        if system not in SYSTEMS or classification not in FINDING_TYPES or kind not in EVIDENCE_KINDS:
            abort(400)
        if not statement or len(statement) > 4000 or (area and (system != 'bodywork_status' or area not in BODY_AREAS)):
            abort(400)
        if classification == 'confirmed' and kind in {'dtc', 'customer_symptom', 'limitation'}:
            abort(400, 'A code or unverified symptom alone cannot confirm diagnosis.')
        if provider not in {'ajebo_fix', 'collaborator'} or priority not in {'essential', 'optional', 'investigation', 'monitoring'}:
            abort(400)
        evidence_id = form.get('evidence_id', type=int)
        if evidence_id:
            evidence = db.session.get(VehicleEvidence, evidence_id)
            if not evidence or evidence.car_id != assessment.car_id or evidence.storage_state != 'available' or evidence.deleted_at:
                abort(400, 'Evidence is not available for this vehicle.')
            if visibility == 'client' and (evidence.visibility != 'client' or evidence.review_status != 'accepted' or not current_stewardship_allows(evidence)):
                abort(400, 'Client disclosure requires accepted client-visible evidence.')
        elif form.get('evidence_id'):
            abort(400)
        db.session.add(AssessmentFinding(
            assessment_id=assessment.id, system=system, body_area=area, classification=classification,
            evidence_kind=kind, statement=statement, measurement=form.get('measurement', '')[:200],
            recommendation=form.get('recommendation', '')[:4000], restoration_options=form.get('restoration_options', '')[:4000],
            provider=provider, priority=priority, visibility=visibility, evidence_id=evidence_id,
            created_by=current_user.id, disclosure_confirmed=visibility == 'client'))
        db.session.commit()
        flash('Finding recorded.', 'success')
        return redirect(url_for('.findings', assessment_id=assessment.id))
    rows = AssessmentFinding.query.filter_by(assessment_id=assessment.id).order_by(AssessmentFinding.id).all()
    evidence = VehicleEvidence.query.filter_by(car_id=assessment.car_id, storage_state='available', deleted_at=None).all()
    return render_template('admin/professional_findings.html', assessment=assessment, findings=rows,
                           systems=SYSTEMS, areas=BODY_AREAS, types=FINDING_TYPES, kinds=EVIDENCE_KINDS, evidence=evidence)

@professional_assessment_bp.post('/admin/assessments/<int:assessment_id>/system-draft')
@login_required
def save_system(assessment_id):
    assessment = VehicleAssessment.query.filter_by(id=assessment_id).with_for_update().populate_existing().first_or_404()
    if resolve_vehicle_authority(current_user.id, assessment.car_id) != 'advisor':
        abort(403)
    if assessment.is_finalized or assessment.status != 'draft' or assessment.consultation.status != 'in_progress':
        abort(409)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    field, value, previous = (data.get(k) for k in ('field', 'value', 'previous'))
    if not all(isinstance(v, str) for v in (field, value, previous)) or field not in SYSTEMS or value not in STATES or previous not in STATES:
        abort(400)
    current = system_states(assessment)[field]
    if current != previous and current != value:
        return jsonify(error='Draft changed elsewhere. Reload before editing.'), 409
    from services.assessment_lifecycle import AssessmentLifecycleService
    from services.assessment_risk_engine import calculate_assessment_risk
    AssessmentLifecycleService.save_draft(assessment_id=assessment.id, actor_user_id=current_user.id, scalar_updates={field: value})
    risk = calculate_assessment_risk(assessment)
    db.session.commit()
    return jsonify(saved=value, risk=risk)


@professional_assessment_bp.route('/admin/consultations/<int:consultation_id>/assessment-billing', methods=['GET', 'POST'])
@login_required
def assessment_billing(consultation_id):
    from models import Consultation
    from models_professional_assessment import ConsultationBillingReference, AssessmentEstimateReference, BillingTreatmentProposal
    from services.assessment_billing import CATEGORIES, consultation_inventory, derive_assessment_payment, verified_document
    consultation = Consultation.query.filter_by(id=consultation_id).with_for_update().first_or_404()
    if resolve_vehicle_authority(current_user.id, consultation.car_id) != 'advisor':
        abort(403)
    inventory = consultation_inventory(consultation, current_user.id)
    reference = db.session.get(ConsultationBillingReference, consultation.id)
    assessment = consultation.assessment
    if request.method == 'POST':
        action = request.form.get('action')
        if request.form.get('confirmed') != 'yes':
            abort(400, 'Professional scope confirmation is required.')
        if action == 'link_fee':
            if reference:
                abort(409, 'An invoice is already linked; correction requires professional review.')
            document = verified_document(inventory, request.form.get('document_id'), 'invoice')
            if ConsultationBillingReference.query.filter_by(invoice_id=document['id']).first():
                abort(409, 'Invoice is already linked to another consultation.')
            db.session.add(ConsultationBillingReference(consultation_id=consultation.id, invoice_id=document['id'], linked_by=current_user.id))
        elif action == 'link_estimate':
            if not assessment or not assessment.is_finalized:
                abort(409, 'Finalize assessment before linking an estimate.')
            document = verified_document(inventory, request.form.get('document_id'), 'estimate')
            finding = db.session.get(AssessmentFinding, request.form.get('finding_id', type=int))
            option, category = request.form.get('option'), request.form.get('category')
            if not finding or finding.assessment_id != assessment.id or finding.visibility != 'client' or not finding.disclosure_confirmed or not finding.recommendation or option not in {'A','B','C'} or category not in CATEGORIES:
                abort(400)
            existing = AssessmentEstimateReference.query.filter_by(finding_id=finding.id, estimate_id=document['id'], option_code=option, category=category).first()
            if not existing:
                db.session.add(AssessmentEstimateReference(assessment_id=assessment.id, finding_id=finding.id, estimate_id=document['id'], option_code=option, category=category, linked_by=current_user.id))
        else:
            abort(400)
        db.session.commit()
        flash('Native Billing document linked. No estimate, approval or payment was created.', 'success')
        return redirect(url_for('.assessment_billing', consultation_id=consultation.id))
    findings = AssessmentFinding.query.filter_by(assessment_id=assessment.id, visibility='client', disclosure_confirmed=True).all() if assessment and assessment.is_finalized else []
    links = AssessmentEstimateReference.query.filter_by(assessment_id=assessment.id).all() if assessment else []
    proposal = None
    if assessment and assessment.is_finalized:
        from models import CarOwnership
        ownerships = CarOwnership.query.filter_by(car_id=consultation.car_id, is_active=True).all()
        if len(ownerships) == 1 and ownerships[0].id == consultation.ownership_id and ownerships[0].user_id == consultation.client_id:
            proposal = BillingTreatmentProposal.query.filter_by(assessment_id=assessment.id,
                revision=1, owner_id=consultation.client_id, vehicle_id=consultation.car_id).first()
    return render_template('admin/assessment_billing.html', proposal=proposal, consultation=consultation, payment=derive_assessment_payment(reference, inventory), inventory=inventory, findings=findings, links=links, categories=CATEGORIES)


@professional_assessment_bp.post('/admin/assessments/<int:assessment_id>/billing-proposal')
@login_required
def submit_billing_proposal(assessment_id):
    from models import CarOwnership
    from models_professional_assessment import AssessmentReportSnapshot
    from services.billing_proposal_persistence import persist_proposal, ProposalConflict

    assessment = VehicleAssessment.query.filter_by(id=assessment_id).with_for_update().populate_existing().first_or_404()
    if resolve_vehicle_authority(current_user.id, assessment.car_id) != 'advisor':
        abort(403)
    consultation = assessment.consultation
    if not assessment.is_finalized or not consultation or not db.session.get(AssessmentReportSnapshot, assessment.id):
        abort(409, 'A finalized professional assessment is required.')
    ownerships = CarOwnership.query.filter_by(car_id=assessment.car_id, is_active=True).with_for_update().all()
    if len(ownerships) != 1 or ownerships[0].id != consultation.ownership_id or ownerships[0].user_id != consultation.client_id or consultation.car_id != assessment.car_id:
        abort(409, 'Current ownership could not be verified.')
    data = request.get_json(silent=True)
    if request.mimetype == 'application/x-www-form-urlencoded':
        selected = request.form.getlist('finding_id')
        items = []
        for raw in selected:
            if not raw.isdecimal() or len(raw) > 10:
                abort(400)
            items.append({'finding_id': int(raw), 'category': request.form.get('category_'+raw),
                          'priority': request.form.get('priority_'+raw),
                          'description': request.form.get('description_'+raw)})
        data = {'confirmed': request.form.get('confirmed') == 'yes',
                'options': [{'code': request.form.get('option'), 'title': request.form.get('title'), 'items': items}]}
    if not isinstance(data, dict) or set(data) != {'options', 'confirmed'} or data['confirmed'] is not True:
        abort(400)
    findings = AssessmentFinding.query.filter_by(assessment_id=assessment.id, visibility='client', disclosure_confirmed=True).all()
    allowed = {f.id for f in findings if f.recommendation and f.recommendation.strip()}
    # Initial immutable finalized assessment only. Subsequent commercial revisions
    # require a separately designed review workflow, not a caller-supplied number.
    payload = {'assessment_id': assessment.id, 'revision': 1, 'options': data['options']}
    try:
        proposal_id = persist_proposal(db.session.connection(), payload,
            owner_id=consultation.client_id, vehicle_id=assessment.car_id,
            actor_id=current_user.id, allowed_finding_ids=allowed)
        db.session.commit()
    except ProposalConflict:
        db.session.rollback()
        return jsonify(error='A different proposal already exists for this assessment revision.'), 409
    except ValueError:
        db.session.rollback()
        abort(400, 'Invalid technical proposal.')
    if request.mimetype == 'application/x-www-form-urlencoded':
        flash(f'Technical proposal #{proposal_id} recorded. No financial document created.', 'success')
        return redirect(url_for('.assessment_billing', consultation_id=consultation.id))
    return jsonify(proposal_id=proposal_id, status='technical_proposal_recorded',
                   financial_document_created=False)
