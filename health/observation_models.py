"""Append-only concern-specific observation protocol decisions (F08)."""
from datetime import datetime

from sqlalchemy import event

from extensions import db


class ObservationDecision(db.Model):
    __tablename__ = "observation_decisions"
    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id", ondelete="RESTRICT"), nullable=False)
    ownership_id = db.Column(db.Integer, db.ForeignKey("car_ownership.id", ondelete="RESTRICT"), nullable=False)
    concern_id = db.Column(db.Integer, db.ForeignKey("car_faults.id", ondelete="RESTRICT"), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    state = db.Column(db.String(24), nullable=False)
    plan = db.Column(db.JSON, nullable=False)
    result = db.Column(db.JSON, nullable=True)
    evidence_id = db.Column(db.Integer, db.ForeignKey("vehicle_evidence.id", ondelete="RESTRICT"), nullable=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    rationale = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    __table_args__ = (
        db.UniqueConstraint("car_id", "ownership_id", "concern_id", "version", name="uq_observation_decision_version"),
        db.Index("ix_observation_decision_vehicle", "car_id", "ownership_id", "concern_id"),
        db.CheckConstraint("version > 0", name="ck_observation_version"),
        db.CheckConstraint("state IN ('planned', 'monitoring', 'recurrence', 'verified', 'escalated')", name="ck_observation_state"),
        db.CheckConstraint("length(trim(rationale)) > 0", name="ck_observation_rationale"),
        db.CheckConstraint("state <> 'verified' OR (evidence_id IS NOT NULL AND result IS NOT NULL)", name="ck_observation_verification"),
    )


@event.listens_for(ObservationDecision, "before_update")
@event.listens_for(ObservationDecision, "before_delete")
def _immutable(_mapper, _connection, _target):
    raise ValueError("Observation decisions are append-only.")
