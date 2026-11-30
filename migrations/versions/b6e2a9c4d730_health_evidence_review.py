"""Add optional evidence review data to the existing vehicle health history."""
from alembic import op
import sqlalchemy as sa

revision = "b6e2a9c4d730"
down_revision = "a6e4d9b2c731"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("vehicle_health_snapshots") as batch:
        batch.add_column(sa.Column("evidence_context", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("reviewed_by_user_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("review_due_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("review_reason", sa.Text(), nullable=True))
        batch.create_foreign_key(
            "fk_health_snapshot_reviewer", "users", ["reviewed_by_user_id"], ["id"],
            ondelete="SET NULL",
        )


def downgrade():
    with op.batch_alter_table("vehicle_health_snapshots") as batch:
        batch.drop_constraint("fk_health_snapshot_reviewer", type_="foreignkey")
        for column in ("review_reason", "review_due_at", "reviewed_by_user_id", "evidence_context"):
            batch.drop_column(column)
