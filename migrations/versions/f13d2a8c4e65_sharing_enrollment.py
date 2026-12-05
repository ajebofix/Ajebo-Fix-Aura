"""Add short-lived recipient opt-in credentials."""
from alembic import op
import sqlalchemy as sa

revision = "f13d2a8c4e65"
down_revision = "f13c9e6a1d43"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("vehicle_share_enrollments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recipient_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("identity_digest", sa.String(64), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime()),
        sa.CheckConstraint("expires_at > created_at", name="ck_share_enrollment_expiry"))
    op.create_index("ix_share_enrollment_recipient", "vehicle_share_enrollments", ["recipient_user_id", "expires_at"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM vehicle_share_enrollments")).scalar():
        raise RuntimeError("Preserve enrollment history before downgrade.")
    op.drop_index("ix_share_enrollment_recipient", table_name="vehicle_share_enrollments")
    op.drop_table("vehicle_share_enrollments")
