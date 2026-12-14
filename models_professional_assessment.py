"""Additive findings and frozen report records attached to canonical assessments."""
from datetime import datetime
from extensions import db


class AssessmentFinding(db.Model):
    __tablename__ = 'assessment_findings'
    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False, index=True)
    system = db.Column(db.String(40), nullable=False)
    body_area = db.Column(db.String(80))
    classification = db.Column(db.String(30), nullable=False)
    evidence_kind = db.Column(db.String(30), nullable=False)
    statement = db.Column(db.Text, nullable=False)
    measurement = db.Column(db.String(200))
    recommendation = db.Column(db.Text)
    restoration_options = db.Column(db.Text)
    provider = db.Column(db.String(24), nullable=False)
    priority = db.Column(db.String(24), nullable=False)
    visibility = db.Column(db.String(20), nullable=False, default='advisor')
    evidence_id = db.Column(db.Integer, db.ForeignKey('vehicle_evidence.id', ondelete='SET NULL'))
    created_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    disclosure_confirmed = db.Column(db.Boolean, nullable=False, default=False)


class AssessmentReportSnapshot(db.Model):
    __tablename__ = 'assessment_report_snapshots'
    assessment_id = db.Column(db.Integer, db.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), primary_key=True)
    payload = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class AssessmentReportAccess(db.Model):
    """Attributable report download/acknowledgement, not repair authorization."""
    __tablename__ = 'assessment_report_access'
    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    report_version = db.Column(db.String(80), nullable=False)
    action = db.Column(db.String(20), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class ConsultationBillingReference(db.Model):
    """Non-financial reference to a native Billing assessment invoice."""
    __tablename__ = 'consultation_billing_references'
    consultation_id = db.Column(db.Integer, db.ForeignKey('consultations.id', ondelete='RESTRICT'), primary_key=True)
    invoice_id = db.Column(db.String(36), unique=True, nullable=False)
    linked_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    linked_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class AssessmentEstimateReference(db.Model):
    """Technical link only; totals, quote status, and authorization stay in Billing."""
    __tablename__ = 'assessment_estimate_references'
    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False, index=True)
    finding_id = db.Column(db.Integer, db.ForeignKey('assessment_findings.id', ondelete='RESTRICT'), nullable=False)
    estimate_id = db.Column(db.String(36), nullable=False)
    option_code = db.Column(db.String(1), nullable=False)
    category = db.Column(db.String(24), nullable=False)
    linked_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    linked_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('finding_id', 'estimate_id', 'option_code', 'category', name='uq_assessment_estimate_reference'),)


class AssessmentReportVersion(db.Model):
    """Immutable PDF bytes generated during finalization or client addendum."""
    __tablename__ = 'assessment_report_versions'
    assessment_id = db.Column(db.Integer, db.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), primary_key=True)
    version = db.Column(db.String(80), primary_key=True)
    pdf = db.Column(db.LargeBinary, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class AssessmentEntry(db.Model):
    """Versioned work items scoped to a single assessment. Never a media store."""
    __tablename__ = 'assessment_entries'
    id = db.Column(db.Integer, primary_key=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False)
    key = db.Column(db.String(100), nullable=False)
    kind = db.Column(db.String(24), nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    evidence_id = db.Column(db.Integer, db.ForeignKey('vehicle_evidence.id', ondelete='SET NULL'))
    finding_id = db.Column(db.Integer, db.ForeignKey('assessment_findings.id', ondelete='RESTRICT'))
    version = db.Column(db.Integer, nullable=False, default=1)
    payload = db.Column(db.JSON, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('assessment_id', 'key', name='uq_assessment_entry_key'),)


class BillingIdentitySync(db.Model):
    """Durable ID-only handoff task; contact details are read from Aura at retry."""
    __tablename__ = 'billing_identity_sync'
    key = db.Column(db.String(60), primary_key=True)
    owner_user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    ownership_id = db.Column(db.Integer, db.ForeignKey('car_ownership.id', ondelete='RESTRICT'))
    state = db.Column(db.String(20), nullable=False, default='pending')
    attempts = db.Column(db.Integer, nullable=False, default=0)
    next_attempt_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
