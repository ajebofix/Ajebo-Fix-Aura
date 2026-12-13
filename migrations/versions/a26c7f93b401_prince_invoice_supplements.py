"""Add separate supplementary invoices without changing existing financial records."""
from alembic import op
import sqlalchemy as sa

revision = "a26c7f93b401"
down_revision = "d8e4a2b971c0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "prince_invoice_supplements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("prince_tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("subtotal_kobo", sa.BigInteger(), nullable=False),
        sa.Column("discount_kobo", sa.BigInteger(), nullable=False),
        sa.Column("total_kobo", sa.BigInteger(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decision", sa.String(12)),
        sa.Column("decision_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("decision_at", sa.DateTime()),
        sa.Column("evidence_reference", sa.Text()),
        sa.ForeignKeyConstraint(["job_id", "tenant_id"], ["prince_jobs.id", "prince_jobs.tenant_id"],
                                name="fk_prince_supplement_job_tenant", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["job_id"], ["prince_invoices.job_id"], name="fk_prince_supplement_invoice", ondelete="RESTRICT"),
        sa.UniqueConstraint("job_id", "sequence", name="uq_prince_supplement_sequence"),
        sa.CheckConstraint("sequence > 0 AND subtotal_kobo > 0 AND discount_kobo >= 0 "
                           "AND total_kobo = subtotal_kobo - discount_kobo AND total_kobo > 0",
                           name="ck_prince_supplement_totals"),
        sa.CheckConstraint("(decision IS NULL AND decision_by_user_id IS NULL AND decision_at IS NULL AND evidence_reference IS NULL) OR "
                           "(decision IN ('invoiced', 'declined') AND decision IS NOT NULL AND decision_by_user_id IS NOT NULL "
                           "AND decision_at IS NOT NULL AND evidence_reference IS NOT NULL)",
                           name="ck_prince_supplement_decision"),
    )
    for key in ("tenant_id", "job_id"):
        op.create_index("ix_prince_invoice_supplements_" + key, "prince_invoice_supplements", [key])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM prince_invoice_supplements")).scalar():
        raise RuntimeError("Refusing to delete supplementary invoice history")
    op.drop_table("prince_invoice_supplements")
