"""APVAP work items and links to private evidence. No backfill."""
import sqlalchemy as sa
from alembic import op

revision = 'b17d52a4ee01'
down_revision = 'a70f12c4d001'
branch_labels = depends_on = None


def upgrade():
    op.create_table('assessment_entries',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('key', sa.String(100), nullable=False),
        sa.Column('kind', sa.String(24), nullable=False),
        sa.Column('author_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('evidence_id', sa.Integer(), sa.ForeignKey('vehicle_evidence.id', ondelete='SET NULL')),
        sa.Column('finding_id', sa.Integer(), sa.ForeignKey('assessment_findings.id', ondelete='RESTRICT')),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('assessment_id', 'key', name='uq_assessment_entry_key'))


def downgrade():
    if op.get_bind().execute(sa.text('SELECT 1 FROM assessment_entries LIMIT 1')).first():
        raise RuntimeError('Preserve field records. Roll back the application only.')
    op.drop_table('assessment_entries')
