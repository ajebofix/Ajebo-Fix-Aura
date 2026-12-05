"""Record terminal snapshot minimization without rewriting authorization history."""
from alembic import op
import sqlalchemy as sa

revision = "f13c9e6a1d43"
down_revision = "f13b8d5e0c32"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("vehicle_share_grants", sa.Column("snapshot_purged_at", sa.DateTime(), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM vehicle_share_grants WHERE snapshot_purged_at IS NOT NULL")).scalar():
        raise RuntimeError("Preserve snapshot retention history before downgrade.")
    op.drop_column("vehicle_share_grants", "snapshot_purged_at")
