"""Add local-only real pilot clinical preparation ledger.

Revision ID: d8e4a2b971c0
Revises: c5e7a1d9204f
"""
from alembic import op
import sqlalchemy as sa

revision = "d8e4a2b971c0"
down_revision = "c5e7a1d9204f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("prince_live_clinical_preparations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("prince_tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("identity_token", sa.String(64), nullable=False),
        sa.Column("evidence_token", sa.String(64), nullable=False),
        sa.Column("notice_version", sa.String(48), nullable=False),
        sa.Column("consent_channel", sa.String(24), nullable=False),
        sa.Column("evidence_reference", sa.String(80), nullable=False),
        sa.Column("recorded_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("withdrawn_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("withdrawn_at", sa.DateTime()),
        sa.ForeignKeyConstraint(["job_id", "tenant_id"], ["prince_jobs.id", "prince_jobs.tenant_id"],
                                name="fk_prince_live_prep_job_tenant", ondelete="RESTRICT"),
        sa.UniqueConstraint("job_id", name="uq_prince_live_prep_job"),
        sa.CheckConstraint("consent_channel IN ('written_message', 'signed_document')", name="ck_prince_live_prep_channel"),
        sa.CheckConstraint("(withdrawn_at IS NULL AND withdrawn_by_user_id IS NULL) OR "
                           "(withdrawn_at IS NOT NULL AND withdrawn_by_user_id IS NOT NULL)",
                           name="ck_prince_live_prep_withdrawal"))
    op.create_index("ix_prince_live_clinical_preparations_tenant_id",
                    "prince_live_clinical_preparations", ["tenant_id"])


def downgrade():
    op.drop_index("ix_prince_live_clinical_preparations_tenant_id", table_name="prince_live_clinical_preparations")
    op.drop_table("prince_live_clinical_preparations")
