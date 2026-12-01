"""Append-only professional decisions concerning competing vehicle evidence."""
from datetime import datetime

from sqlalchemy import event

from extensions import db


class EvidenceConflictDecision(db.Model):
    __tablename__ = "evidence_conflict_decisions"
    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id", ondelete="RESTRICT"), nullable=False)
    ownership_id = db.Column(db.Integer, db.ForeignKey("car_ownership.id", ondelete="RESTRICT"), nullable=False)
    case_key = db.Column(db.String(64), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    state = db.Column(db.String(24), nullable=False)
    kind = db.Column(db.String(32), nullable=False)
    scope = db.Column(db.String(100), nullable=False)
    sources = db.Column(db.JSON, nullable=False)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    rationale = db.Column(db.Text, nullable=False)
    verification_required = db.Column(db.Text, nullable=False)
    resolution_kind = db.Column(db.String(32), nullable=True)
    resolution_source_key = db.Column(db.String(128), nullable=True)
    evidence_relevance = db.Column(db.Text, nullable=True)
    supporting_evidence_id = db.Column(db.Integer, db.ForeignKey("vehicle_evidence.id", ondelete="RESTRICT"), nullable=True)
    supporting_evidence_snapshot = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("car_id", "ownership_id", "case_key", "version", name="uq_evidence_conflict_version"),
        db.Index("ix_evidence_conflict_vehicle", "car_id", "ownership_id", "case_key"),
        db.CheckConstraint("version > 0", name="ck_evidence_conflict_version"),
        db.CheckConstraint("state IN ('identified', 'awaiting_evidence', 'under_review', 'monitoring', 'reconciled')", name="ck_evidence_conflict_state"),
        db.CheckConstraint("length(trim(rationale)) > 0 AND length(trim(verification_required)) > 0", name="ck_evidence_conflict_reason"),
        db.CheckConstraint("(state = 'reconciled' AND supporting_evidence_id IS NOT NULL AND supporting_evidence_snapshot IS NOT NULL AND resolution_kind IS NOT NULL AND evidence_relevance IS NOT NULL AND length(trim(evidence_relevance)) > 0) OR (state <> 'reconciled' AND resolution_kind IS NULL)", name="ck_evidence_conflict_resolution"),
        db.CheckConstraint("(resolution_kind IN ('finding_supported', 'finding_not_supported') AND resolution_source_key IS NOT NULL) OR ((resolution_kind IS NULL OR resolution_kind IN ('condition_changed', 'scope_difference')) AND resolution_source_key IS NULL)", name="ck_evidence_conflict_selected_source"),
        db.CheckConstraint("resolution_kind IS NULL OR resolution_kind IN ('condition_changed', 'scope_difference', 'finding_supported', 'finding_not_supported')", name="ck_evidence_conflict_resolution_kind"),
    )


@event.listens_for(EvidenceConflictDecision, "before_update")
@event.listens_for(EvidenceConflictDecision, "before_delete")
def _immutable(_mapper, _connection, _target):
    raise ValueError("Conflict decisions are append-only; record another decision.")
