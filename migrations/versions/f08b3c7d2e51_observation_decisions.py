"""Add observation decisions without changing existing vehicle records."""
from alembic import op
import sqlalchemy as sa

revision = "f08b3c7d2e51"
down_revision = "f05c9a7e2b41"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "observation_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("car_id", sa.Integer(), sa.ForeignKey("cars.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ownership_id", sa.Integer(), sa.ForeignKey("car_ownership.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("concern_id", sa.Integer(), sa.ForeignKey("car_faults.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("vehicle_evidence.id", ondelete="RESTRICT")),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("car_id", "ownership_id", "concern_id", "version", name="uq_observation_decision_version"),
        sa.CheckConstraint("version > 0", name="ck_observation_version"),
        sa.CheckConstraint("state IN ('planned', 'monitoring', 'recurrence', 'verified', 'escalated')", name="ck_observation_state"),
        sa.CheckConstraint("length(trim(rationale)) > 0", name="ck_observation_rationale"),
        sa.CheckConstraint("state <> 'verified' OR (evidence_id IS NOT NULL AND result IS NOT NULL)", name="ck_observation_verification"),
    )
    op.create_index("ix_observation_decision_vehicle", "observation_decisions", ["car_id", "ownership_id", "concern_id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM observation_decisions")).scalar():
        raise RuntimeError("Preserve observation history before destructive downgrade.")
    op.drop_index("ix_observation_decision_vehicle", table_name="observation_decisions")
    op.drop_table("observation_decisions")
