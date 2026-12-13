"""Add optional encrypted Prince contact fields and contact release markers.
Revision ID: c5e7a1d9204f
Revises: b842df5e013c
"""
from alembic import op
import sqlalchemy as sa

revision = "c5e7a1d9204f"
down_revision = "b842df5e013c"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("prince_tenants", sa.Column("contact_details_notice_version", sa.String(48)))
    op.add_column("prince_customers", sa.Column("delivery_address_ciphertext", sa.Text()))
    op.add_column("prince_customers", sa.Column("alternate_phone_ciphertext", sa.Text()))
    op.add_column("prince_customers", sa.Column("contact_notice_version", sa.String(48)))


def downgrade():
    for name in ("contact_notice_version", "alternate_phone_ciphertext", "delivery_address_ciphertext"):
        op.drop_column("prince_customers", name)
    op.drop_column("prince_tenants", "contact_details_notice_version")
