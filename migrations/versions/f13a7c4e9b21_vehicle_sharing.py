"""F13: additive recipient-bound sharing authorizations and minimal audit."""
from alembic import op
import sqlalchemy as sa

revision = "f13a7c4e9b21"
down_revision = "f08b3c7d2e51"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "vehicle_share_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("reference", sa.String(36), nullable=False, unique=True),
        sa.Column("car_id", sa.Integer(), sa.ForeignKey("cars.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ownership_id", sa.Integer(), sa.ForeignKey("car_ownership.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient_identity_digest", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("snapshot_version", sa.Integer(), nullable=False),
        sa.Column("snapshot_digest", sa.String(64), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime()),
        sa.Column("invalidated_at", sa.DateTime()),
        sa.Column("invalidation_reason", sa.String(20)),
        sa.Column("redeemed_at", sa.DateTime()),
        sa.Column("last_access_at", sa.DateTime()),
        sa.CheckConstraint("purpose IN ('mechanic', 'buyer')", name="ck_vehicle_share_purpose"),
        sa.CheckConstraint("owner_user_id <> recipient_user_id", name="ck_vehicle_share_distinct_users"),
        sa.CheckConstraint("expires_at > created_at", name="ck_vehicle_share_expiry"),
        sa.CheckConstraint("snapshot_version = 1", name="ck_vehicle_share_version"),
        sa.CheckConstraint("length(token_hash) = 64 AND length(snapshot_digest) = 64 AND length(recipient_identity_digest) = 64", name="ck_vehicle_share_digests"),
        sa.CheckConstraint("(invalidated_at IS NULL AND invalidation_reason IS NULL) OR (invalidated_at IS NOT NULL AND invalidation_reason IS NOT NULL AND invalidation_reason IN ('invalidated', 'superseded'))", name="ck_vehicle_share_invalidation"),
    )
    op.create_index("ix_vehicle_share_owner", "vehicle_share_grants", ["ownership_id", "created_at"])
    op.create_index("ix_vehicle_share_recipient", "vehicle_share_grants", ["recipient_user_id", "expires_at"])
    op.create_table(
        "vehicle_share_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("grant_id", sa.Integer(), sa.ForeignKey("vehicle_share_grants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("action IN ('created', 'redeemed', 'accessed', 'revoked', 'invalidated', 'superseded')", name="ck_vehicle_share_audit_action"),
    )
    op.create_index("ix_vehicle_share_audit_grant", "vehicle_share_audit", ["grant_id", "created_at"])


def downgrade():
    connection = op.get_bind()
    for table in ("vehicle_share_audit", "vehicle_share_grants"):
        if connection.execute(sa.text("SELECT count(*) FROM " + table)).scalar():
            raise RuntimeError("Preserve sharing audit and authorization records before destructive downgrade.")
    op.drop_index("ix_vehicle_share_audit_grant", table_name="vehicle_share_audit")
    op.drop_table("vehicle_share_audit")
    op.drop_index("ix_vehicle_share_recipient", table_name="vehicle_share_grants")
    op.drop_index("ix_vehicle_share_owner", table_name="vehicle_share_grants")
    op.drop_table("vehicle_share_grants")
