"""Add professional assessment coverage and findings without transforming history."""
from alembic import op
import sqlalchemy as sa
revision = 'a70f12c4d001'
down_revision = 'f13d2a8c4e65'
branch_labels = None
depends_on = None
FIELDS = ('braking_status', 'battery_status', 'ac_status', 'bodywork_status', 'interior_status', 'tyres_status', 'safety_status')


def upgrade():
    for field in FIELDS:
        op.add_column('vehicle_assessments', sa.Column(field, sa.String(30), nullable=True))
    op.add_column("vehicle_assessments", sa.Column("assessment_location", sa.String(200)))
    op.add_column("vehicle_assessments", sa.Column("assessment_scope", sa.Text()))
    op.add_column("vehicle_assessments", sa.Column("assessment_limitations", sa.Text()))
    op.create_table('assessment_findings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('system', sa.String(40), nullable=False),
        sa.Column('body_area', sa.String(80)),
        sa.Column('classification', sa.String(30), nullable=False),
        sa.Column('evidence_kind', sa.String(30), nullable=False),
        sa.Column('statement', sa.Text(), nullable=False),
        sa.Column('measurement', sa.String(200)),
        sa.Column('recommendation', sa.Text()),
        sa.Column('restoration_options', sa.Text()),
        sa.Column('provider', sa.String(24), nullable=False),
        sa.Column('priority', sa.String(24), nullable=False),
        sa.Column('visibility', sa.String(20), nullable=False),
        sa.Column('evidence_id', sa.Integer(), sa.ForeignKey('vehicle_evidence.id', ondelete='SET NULL')),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('disclosure_confirmed', sa.Boolean(), nullable=False))
    op.create_index('ix_assessment_findings_assessment_id', 'assessment_findings', ['assessment_id'])
    op.create_table('assessment_report_snapshots',
        sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False))

    op.create_table('assessment_report_access',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('report_version', sa.String(80), nullable=False),
        sa.Column('action', sa.String(20), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False))
    op.create_index('ix_assessment_report_access_assessment_id', 'assessment_report_access', ['assessment_id'])

    op.create_table('consultation_billing_references',
        sa.Column('consultation_id', sa.Integer(), sa.ForeignKey('consultations.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('invoice_id', sa.String(36), nullable=False, unique=True),
        sa.Column('linked_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('linked_at', sa.DateTime(), nullable=False))
    op.create_table('assessment_estimate_references',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('finding_id', sa.Integer(), sa.ForeignKey('assessment_findings.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('estimate_id', sa.String(36), nullable=False),
        sa.Column('option_code', sa.String(1), nullable=False),
        sa.Column('category', sa.String(24), nullable=False),
        sa.Column('linked_by', sa.Integer(), sa.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('linked_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('finding_id', 'estimate_id', 'option_code', 'category', name='uq_assessment_estimate_reference'))
    op.create_index('ix_assessment_estimate_references_assessment_id', 'assessment_estimate_references', ['assessment_id'])

    op.create_table('assessment_report_versions',
        sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('vehicle_assessments.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('version', sa.String(80), primary_key=True),
        sa.Column('pdf', sa.LargeBinary(), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False))

    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION aura_protect_assessment_archive() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Finalized assessment archives cannot be rewritten';
            END;
            $$;
        """)
        op.execute("""
            CREATE TRIGGER protect_assessment_snapshot
            BEFORE UPDATE OR DELETE ON assessment_report_snapshots
            FOR EACH ROW EXECUTE FUNCTION aura_protect_assessment_archive()
        """)
        op.execute("""
            CREATE TRIGGER protect_assessment_version
            BEFORE UPDATE OR DELETE ON assessment_report_versions
            FOR EACH ROW EXECUTE FUNCTION aura_protect_assessment_archive()
        """)


def downgrade():
    connection = op.get_bind()
    for table in ('assessment_report_versions', 'assessment_estimate_references', 'consultation_billing_references', 'assessment_report_access', 'assessment_report_snapshots', 'assessment_findings'):
        if connection.execute(sa.text(f'SELECT count(*) FROM {table}')).scalar():
            raise RuntimeError('Professional records exist; use a forward fix or verified backup.')
    predicate = ' OR '.join(f'{field} IS NOT NULL' for field in (*FIELDS, 'assessment_location', 'assessment_scope', 'assessment_limitations'))
    if connection.execute(sa.text(f'SELECT count(*) FROM vehicle_assessments WHERE {predicate}')).scalar():
        raise RuntimeError('Professional inspection data exists; downgrade would lose history.')
    op.drop_table('assessment_report_versions')
    op.drop_table('assessment_estimate_references')
    op.drop_table('consultation_billing_references')
    op.drop_table('assessment_report_access')
    op.drop_table('assessment_report_snapshots')
    op.drop_table('assessment_findings')
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('DROP FUNCTION aura_protect_assessment_archive()')
    for field in reversed((*FIELDS, "assessment_location", "assessment_scope", "assessment_limitations")):
        op.drop_column('vehicle_assessments', field)
