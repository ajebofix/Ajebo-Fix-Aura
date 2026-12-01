"""Add an isolated evidence conflict decision ledger."""
from alembic import op
import sqlalchemy as sa

revision = "f05c9a7e2b41"
down_revision = "b6e2a9c4d730"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "evidence_conflict_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("car_id", sa.Integer(), sa.ForeignKey("cars.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ownership_id", sa.Integer(), sa.ForeignKey("car_ownership.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("case_key", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("scope", sa.String(100), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("verification_required", sa.Text(), nullable=False),
        sa.Column("resolution_kind", sa.String(32)),
        sa.Column("resolution_source_key", sa.String(128)),
        sa.Column("evidence_relevance", sa.Text()),
        sa.Column("supporting_evidence_id", sa.Integer(), sa.ForeignKey("vehicle_evidence.id", ondelete="RESTRICT")),
        sa.Column("supporting_evidence_snapshot", sa.JSON()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("car_id", "ownership_id", "case_key", "version", name="uq_evidence_conflict_version"),
        sa.CheckConstraint("version > 0", name="ck_evidence_conflict_version"),
        sa.CheckConstraint("state IN ('identified', 'awaiting_evidence', 'under_review', 'monitoring', 'reconciled')", name="ck_evidence_conflict_state"),
        sa.CheckConstraint("length(trim(rationale)) > 0 AND length(trim(verification_required)) > 0", name="ck_evidence_conflict_reason"),
        sa.CheckConstraint("(state = 'reconciled' AND supporting_evidence_id IS NOT NULL AND supporting_evidence_snapshot IS NOT NULL AND resolution_kind IS NOT NULL AND evidence_relevance IS NOT NULL AND length(trim(evidence_relevance)) > 0) OR (state <> 'reconciled' AND resolution_kind IS NULL)", name="ck_evidence_conflict_resolution"),
        sa.CheckConstraint("(resolution_kind IN ('finding_supported', 'finding_not_supported') AND resolution_source_key IS NOT NULL) OR ((resolution_kind IS NULL OR resolution_kind IN ('condition_changed', 'scope_difference')) AND resolution_source_key IS NULL)", name="ck_evidence_conflict_selected_source"),
        sa.CheckConstraint("resolution_kind IS NULL OR resolution_kind IN ('condition_changed', 'scope_difference', 'finding_supported', 'finding_not_supported')", name="ck_evidence_conflict_resolution_kind"),
    )
    op.create_index("ix_evidence_conflict_vehicle", "evidence_conflict_decisions", ["car_id", "ownership_id", "case_key"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM evidence_conflict_decisions")).scalar():
        raise RuntimeError("Export and preserve conflict decisions before any destructive downgrade.")
    op.drop_index("ix_evidence_conflict_vehicle", table_name="evidence_conflict_decisions")
    op.drop_table("evidence_conflict_decisions")
