"""Professional field findings; no new media store or financial ledger."""
from flask import Blueprint, abort, flash, jsonify, make_response, redirect, render_template, request, url_for
from flask_login import login_required, current_user

from sqlalchemy.exc import IntegrityError
from services import assessment_billing as fees
from extensions import db
from models import VehicleAssessment
from models_professional_assessment import AssessmentFinding
from evidence.models import VehicleEvidence
from services.assessment_field import Entry, editable, available, capture, compose, draft
from security.access import resolve_vehicle_authority
from services.assessment_systems import SYSTEMS, BODY_AREAS, FINDING_TYPES, EVIDENCE_KINDS, STATES, system_states
from services.assessment_protocol import protocol

professional_assessment_bp = Blueprint('professional_assessment', __name__)
professional_assessment_bp.route("/admin/assessments/<int:assessment_id>/protocol", methods=["GET", "POST"])(protocol)


professional_assessment_bp.post('/admin/assessments/<int:assessment_id>/capture')(capture)
professional_assessment_bp.post('/admin/assessments/<int:assessment_id>/compose')(compose)


@professional_assessment_bp.route('/admin/assessments/<int:assessment_id>/findings', methods=['GET', 'POST'])
@login_required
def findings(assessment_id):
    assessment = VehicleAssessment.query.filter_by(id=assessment_id).with_for_update().first_or_404()
    if resolve_vehicle_authority(current_user.id, assessment.car_id) != 'advisor':
        abort(403)
    composer = draft(assessment_id)
    if request.method == 'POST':
        editable(assessment_id)
        if (composer.version if composer else 0) != request.form.get('revision', 0, type=int):
            abort(409)
        if assessment.is_finalized or assessment.status != 'draft' or assessment.consultation.status != 'in_progress':
            abort(409)
        form = request.form
        target = form.get('target_finding_id', '').strip()
        finding = None
        if target:
            if not target.isascii() or not target.isdigit() or len(target) > 9:
                abort(400)
            finding = AssessmentFinding.query.filter_by(id=int(target), assessment_id=assessment.id).with_for_update().first_or_404()
        visibility = 'client' if form.get('disclosure_confirmed') == 'yes' or (finding and finding.visibility == 'client' and finding.disclosure_confirmed) else 'advisor'
        if not finding:
            system, classification, kind = (form.get(k, '') for k in ('system', 'classification', 'evidence_kind'))
            area = form.get('body_area') or None
            statement = form.get('statement', '').strip()
            provider = form.get('provider', 'ajebo_fix')
            priority = form.get('priority', 'investigation')
            if system not in SYSTEMS or classification not in FINDING_TYPES or kind not in EVIDENCE_KINDS:
                abort(400)
            if not statement or len(statement) > 4000 or (area and (system != 'bodywork_status' or area not in BODY_AREAS)):
                abort(400)
            if classification == 'confirmed' and kind in {'dtc', 'customer_symptom', 'limitation'}:
                abort(400, 'A code or unverified symptom alone cannot confirm diagnosis.')
            if provider not in {'ajebo_fix', 'collaborator'} or priority not in {'essential', 'optional', 'investigation', 'monitoring'}:
                abort(400)
        ids = list(dict.fromkeys(x for x in form.getlist('evidence_id') if x))
        if len(ids) > 16 or any(not x.isascii() or not x.isdigit() or len(x) > 9 or str(int(x)) != x for x in ids):
            abort(400)
        # Keep already-linked attachments and limit each finding to 16 distinct files.
        current_links = {str(row.evidence_id): row for row in Entry.query.filter_by(
            assessment_id=assessment.id, kind='attachment', finding_id=finding.id).all()} if finding else {}
        if len(set(current_links) | set(ids)) > 16:
            abort(400, 'A finding can contain at most 16 attachments.')
        approved = []
        for value in ids:
            media = VehicleEvidence.query.filter_by(id=int(value)).with_for_update().first()
            if not available(media, assessment.car_id):
                abort(400, 'Attachment unavailable for this vehicle.')
            if visibility == 'client' and (media.visibility != 'client' or media.review_status != 'accepted'):
                # Only an advisor's own pending uploads in this exact assessment may
                # be released here, and only through an explicit per-file review.
                release = form.get('release_'+value) == 'yes' and form.get('disclosure_confirmed') == 'yes'
                own_upload = Entry.query.filter_by(assessment_id=assessment.id, kind='upload',
                    author_id=current_user.id, evidence_id=media.id).first()
                if not (release and own_upload and media.uploaded_by_user_id == current_user.id
                        and media.purpose == 'assessment_evidence' and media.review_status == 'pending_review'
                        and media.visibility == 'advisor' and media.evidence_type in ('image','video')):
                    abort(400, 'Client report attachments require reviewed client-visible evidence. Confirm each file or save privately.')
                approved.append(media)
        if approved:
            from evidence.review import review_evidence, EvidenceReviewError
            try:
                for media in approved:
                    media.visibility = 'client'
                    review_evidence(reviewer_user_id=current_user.id, evidence_id=media.id,
                                    decision='accepted', reason_code='advisor_verified', commit=False)
            except EvidenceReviewError:
                db.session.rollback()
                abort(409, 'Evidence review could not be saved. Retry without publishing.')
        if finding:
            # Existing finding wording is preserved. Disclosure is explicit and never automatic.
            if form.get('disclosure_confirmed') == 'yes':
                finding.visibility = 'client'
                finding.disclosure_confirmed = True
            if ids and finding.evidence_id is None:
                finding.evidence_id = int(ids[0])
        else:
            finding = AssessmentFinding(
                assessment_id=assessment.id, system=system, body_area=area, classification=classification,
                evidence_kind=kind, statement=statement, measurement=form.get('measurement', '')[:200],
                recommendation=form.get('recommendation', '')[:4000], restoration_options=form.get('restoration_options', '')[:4000],
                provider=provider, priority=priority, visibility=visibility, evidence_id=int(ids[0]) if ids else None,
                created_by=current_user.id, disclosure_confirmed=visibility == 'client')
            db.session.add(finding)
            db.session.flush()
        for value in ids:
            row = current_links.get(value)
            payload = dict({field: form.get(field+'_'+value, '')[:400] for field in ('caption', 'annotation', 'captured')},
                illustrate='yes' if visibility=='client' and (form.get('illustrate')=='yes' or form.get('release_'+value)=='yes') else 'no')
            if row:
                row.payload = dict(row.payload, **{k:v for k,v in payload.items() if v and v!='no'})
            else:
                db.session.add(Entry(assessment_id=assessment.id, kind='attachment',
                    key=f'link:{finding.id}:{value}', author_id=current_user.id,
                    evidence_id=int(value), finding_id=finding.id, payload=payload))
        if composer:
            composer.payload = {}
            composer.version += 1
        db.session.commit()
        flash('Finding and evidence saved.' if not target else 'Existing finding updated without changing its wording.', 'success')
        return redirect(url_for('.findings', assessment_id=assessment.id))
    rows = AssessmentFinding.query.filter_by(assessment_id=assessment.id).order_by(AssessmentFinding.id).all()
    evidence = VehicleEvidence.query.filter_by(car_id=assessment.car_id, storage_state='available', deleted_at=None).all()
    return render_template('admin/professional_findings.html', assessment=assessment, findings=rows,
                           systems=SYSTEMS, areas=BODY_AREAS, types=FINDING_TYPES, kinds=EVIDENCE_KINDS, evidence=[e for e in evidence if available(e, assessment.car_id)],
                           links=Entry.query.filter_by(assessment_id=assessment.id, kind='attachment').all(),
                           revision=composer.version if composer else 0, saved=composer.payload if composer else {})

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
    from services.assessment_protocol import safe_summary, incorporate_coverage
    risk = incorporate_coverage(calculate_assessment_risk(assessment),safe_summary(assessment.id))
    db.session.commit()
    return jsonify(saved=value, risk=risk)


@professional_assessment_bp.route('/admin/consultations/<int:consultation_id>/assessment-billing', methods=['GET', 'POST'])
@login_required
def assessment_billing(consultation_id):
    from models import Consultation
    from models_professional_assessment import ConsultationBillingReference, AssessmentEstimateReference
    from services.assessment_billing import CATEGORIES, consultation_inventory, derive_assessment_payment, verified_document
    consultation = Consultation.query.filter_by(id=consultation_id).with_for_update().first_or_404()
    if resolve_vehicle_authority(current_user.id, consultation.car_id) != 'advisor':
        abort(403)
    inventory = consultation_inventory(consultation, current_user.id)
    reference = db.session.get(ConsultationBillingReference, consultation.id)
    assessment = consultation.assessment
    items = []
    if assessment and assessment.is_finalized and inventory.get('state') == 'linked':
        for item in Entry.query.filter_by(assessment_id=assessment.id,kind='protocol'):
            if item.key.startswith('handoff-'):
                items.append(item.payload)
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
    payment_inventory = inventory
    if reference and inventory['state'] == 'linked':
        # The general register is capped. Look up the exact fee even on a busy vehicle.
        if len(inventory['documents']) == 75 or len(inventory.get('payments', [])) == 100:
            payment_inventory = consultation_inventory(consultation, current_user.id, reference)
    response = make_response(render_template(
        'admin/assessment_billing.html', consultation=consultation,
        payment=derive_assessment_payment(reference, payment_inventory), reference=reference,
        inventory=inventory, findings=findings, links=links, categories=CATEGORIES, items=items))
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@professional_assessment_bp.route('/admin/consultations/<int:consultation_id>/assessment-billing/workspace',
                                  methods=['GET', 'POST'])
@login_required
def assessment_workspace(consultation_id):
    from models import Consultation
    from models_professional_assessment import ConsultationBillingReference

    writing = request.method == 'POST'
    query = Consultation.query.filter_by(id=consultation_id)
    consultation = (query.with_for_update() if writing else query).first_or_404()
    if resolve_vehicle_authority(current_user.id, consultation.car_id) != 'advisor':
        abort(403)
    ownership = fees.current_ownership(consultation, lock=writing)
    back = url_for('.assessment_billing', consultation_id=consultation_id)
    workspace = url_for('.assessment_workspace', consultation_id=consultation_id)
    action = request.form.get('action') if writing else 'view'
    if writing and action not in ('open', 'record'):
        abort(400)
    try:
        if not ownership:
            raise fees.FeeReviewRequired('Check the current owner of this vehicle before opening Billing.')
        reference = db.session.get(ConsultationBillingReference, consultation.id)
        context = fees.fee_context(consultation, current_user.id, reference)
        if action == 'open':
            fees.submit_fee_action(consultation, ownership, context)
            db.session.commit()
            return redirect(workspace, 303)
        inventory = fees.consultation_inventory(consultation, current_user.id, reference)
        payment = fees.derive_assessment_payment(reference, inventory)
        intent = None
        if payment['state'] != 'confirmed':
            intent = fees.fee_intent(context, payment, inventory)
        if action == 'record':
            if not intent:
                raise fees.FeeReviewRequired('This assessment fee is already paid.')
            details = fees.payment_details(request.form, intent)
            fees.submit_fee_action(consultation, ownership, intent, details=details)
            db.session.commit()
            flash('Assessment payment recorded in Billing.', 'success')
            return redirect(back, 303)
        response = make_response(render_template(
            'billing/assessment_workspace.html', consultation=consultation, ownership=ownership,
            payment=payment, back=back, today=fees.lagos_today(), methods=fees.METHODS,
            has_invoices=any(d['kind'] == 'invoice' and d['native_created'] for d in inventory['documents']),
            balance=intent and intent['expected_balance'],
            intent=intent and fees.intent_signer().dumps(intent)))
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    except fees.FeeReviewRequired as exc:
        db.session.rollback()
        flash(str(exc), 'warning')
    except (fees.BillingBridgeUnavailable, IntegrityError):
        db.session.rollback()
        flash('Billing could not verify the result. Reopen the workspace to check before retrying.', 'warning')
    return redirect(back, 303)


@professional_assessment_bp.post('/admin/consultations/<int:consultation_id>/native-billing')
@login_required
def native_billing(consultation_id):
    from models import Consultation
    from services import native_billing_handoff as handoff
    consultation = Consultation.query.filter_by(id=consultation_id).first_or_404()
    if resolve_vehicle_authority(current_user.id, consultation.car_id) != 'advisor':
        abort(403)
    if not handoff.enabled():
        return redirect(url_for('.assessment_billing', consultation_id=consultation_id), 303)
    if consultation.status not in ('scheduled', 'in_progress', 'completed'):
        flash('Confirm the consultation before opening a commercial job.', 'warning')
        return redirect(url_for('admin.admin_consultations'), 303)
    purpose = request.form.get('purpose')
    if purpose not in ('assessment_fee', 'repair_estimate'):
        abort(400)
    try:
        ownership = fees.current_ownership(consultation, lock=True)
        if not ownership:
            raise fees.BillingBridgeUnavailable('Confirm active vehicle ownership.')
        target = handoff.open_consultation(consultation, ownership, current_user.id, purpose)
        db.session.commit()
    except (fees.BillingBridgeUnavailable, IntegrityError) as exc:
        db.session.rollback()
        flash(str(exc) if isinstance(exc, fees.BillingBridgeUnavailable) else 'Billing link conflict. No duplicate was created.', 'warning')
        return redirect(url_for('admin.admin_consultations'), 303)
    return handoff.navigation_response(target)


@professional_assessment_bp.get('/admin/assessments/<int:assessment_id>/export-preview')
@login_required
def export_preview(assessment_id):
    assessment = VehicleAssessment.query.get_or_404(assessment_id)
    if resolve_vehicle_authority(current_user.id, assessment.car_id) != 'advisor':
        abort(403)
    if assessment.is_finalized:
        return redirect(url_for('assessment_reports.assessment_report', assessment_id=assessment.id))
    editable(assessment.id)
    from services.assessment_report_builder import build_assessment_report
    report = build_assessment_report(assessment=assessment, draft_preview=True)
    response = make_response(render_template('reports/assessment_report.html',
        report=report, car=assessment.car, print_mode=False, draft_preview=True, frozen_report=False, archived_versions=[]))
    response.headers['Cache-Control'] = 'private, no-store'
    return response
