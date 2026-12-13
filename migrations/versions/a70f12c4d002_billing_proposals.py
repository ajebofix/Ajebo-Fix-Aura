"""Add technical Billing proposal storage without modifying existing records."""
from alembic import op
import sqlalchemy as sa

revision = "a70f12c4d002"
down_revision = "a70f12c4d001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "billing_treatment_proposals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("assessment_id", sa.Integer(), sa.ForeignKey("vehicle_assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint("assessment_id", "revision", "owner_id", "vehicle_id",
                            name="uq_billing_proposal_source"),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM billing_treatment_proposals")).scalar():
        raise RuntimeError("Technical proposals exist; use a forward fix or verified backup.")
    op.drop_table("billing_treatment_proposals")
