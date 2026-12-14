"""Add durable Billing identity sync requests without copying personal data."""
import sqlalchemy as sa
from alembic import op

revision = 'c94d61e70501'
down_revision = 'b17d52a4ee01'
branch_labels = depends_on = None


def upgrade():
    op.create_table('billing_identity_sync',
        sa.Column('key', sa.String(60), primary_key=True),
        sa.Column('owner_user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('ownership_id', sa.Integer(), sa.ForeignKey('car_ownership.id', ondelete='RESTRICT')),
        sa.Column('state', sa.String(20), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('next_attempt_at', sa.DateTime(), nullable=False))


def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM billing_identity_sync LIMIT 1')).first():
        raise RuntimeError('Preserve billing sync tasks; disable the integration instead.')
    op.drop_table('billing_identity_sync')
