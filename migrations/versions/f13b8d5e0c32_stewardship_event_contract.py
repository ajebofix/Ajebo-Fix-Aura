"""Extend the PostgreSQL canonical event contract for internal stewardship.

Preserve every existing event family, and refuse downgrade with new history.
No historical event backfill.
"""
from alembic import op
import sqlalchemy as sa

revision = "f13b8d5e0c32"
down_revision = "f13a7c4e9b21"
branch_labels = None
depends_on = None

CONCERN_EVENT_TYPES = (
    "concern.reported",
    "concern.review_started",
    "concern.monitoring_started",
    "concern.resolved",
    "concern.reopened",
    "concern.corrected",
)
EVIDENCE_EVENT_TYPES = ("evidence.reviewed", "evidence.linked")
CONSULTATION_EVENT_TYPES = (
    "consultation.requested",
    "consultation.scheduled",
    "consultation.started",
    "consultation.completed",
)
ASSESSMENT_EVENT_TYPES = (
    "assessment.created",
    "assessment.finalized",
    "assessment.corrected",
)
TREATMENT_PLAN_EVENT_TYPES = (
    "treatment.proposed",
    "treatment.authorized",
    "treatment.scheduled",
    "treatment.started",
    "treatment.monitoring_started",
    "treatment.completed",
    "treatment.deferred",
    "treatment.cancelled",
    "treatment.escalated",
    "treatment.outcome_recorded",
)
TREATMENT_ACTION_EVENT_TYPES = (
    "treatment_action.created",
    "treatment_action.scheduled",
    "treatment_action.started",
    "treatment_action.completed",
    "treatment_action.deferred",
    "treatment_action.cancelled",
)
DRIVER_OBSERVATION_EVENT_TYPES = ("driver_observation.checkin_recorded",)
CARE_SIGNAL_EVENT_TYPES = (
    "care_signal.raised",
    "care_signal.acknowledged",
    "care_signal.resolved",
)
PRIORITY_EVENT_TYPES = (
    "priority.requested",
    "priority.review_started",
    "priority.accepted",
    "priority.deferred",
    "priority.resolved",
    "priority.cancelled",
)


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _canonical_pair_condition(*, include_service: bool) -> str:
    parts = [
        "subject_type IS NULL",
        "(subject_type = 'reported_concern' AND event_type IN "
        f"({_quoted(CONCERN_EVENT_TYPES)}))",
        "(subject_type = 'vehicle_evidence' AND event_type IN "
        f"({_quoted(EVIDENCE_EVENT_TYPES)}))",
        "(subject_type = 'consultation' AND event_type IN "
        f"({_quoted(CONSULTATION_EVENT_TYPES)}))",
        "(subject_type = 'vehicle_assessment' AND event_type IN "
        f"({_quoted(ASSESSMENT_EVENT_TYPES)}))",
        "(subject_type = 'treatment_plan' AND event_type IN "
        f"({_quoted(TREATMENT_PLAN_EVENT_TYPES)}))",
        "(subject_type = 'treatment_action' AND event_type IN "
        f"({_quoted(TREATMENT_ACTION_EVENT_TYPES)}))",
        "(subject_type = 'driver_checkin' AND event_type IN "
        f"({_quoted(DRIVER_OBSERVATION_EVENT_TYPES)}))",
        "(subject_type = 'vehicle_health_alert' AND event_type IN "
        f"({_quoted(CARE_SIGNAL_EVENT_TYPES)}))",
        "(subject_type = 'priority_request' AND event_type IN "
        f"({_quoted(PRIORITY_EVENT_TYPES)}))",
    ]
    if include_service:
        parts.append("(subject_type = 'service_record' AND event_type = 'service')")
    return " OR ".join(parts)



PAIR = "ck_vehicle_events_canonical_subject_event"
CONTRACT = "ck_vehicle_events_stewardship_contract"
NEW_PAIR = "(subject_type = 'vehicle_ownership' AND event_type IN ('stewardship.transferred', 'stewardship.reassigned'))"


def upgrade():
    if op.get_bind().dialect.name == "sqlite":
        return
    op.drop_constraint(PAIR, "vehicle_events", type_="check")
    op.create_check_constraint(PAIR, "vehicle_events",
        _canonical_pair_condition(include_service=True) + " OR " + NEW_PAIR)
    op.create_check_constraint(CONTRACT, "vehicle_events", """
        (event_type NOT IN ('stewardship.transferred', 'stewardship.reassigned')
         AND subject_type IS DISTINCT FROM 'vehicle_ownership')
        OR (
            subject_type IS NOT NULL AND subject_type = 'vehicle_ownership'
            AND schema_version IS NOT NULL AND schema_version = 1
            AND subject_id IS NOT NULL AND subject_id = ownership_id
            AND actor_type IS NOT NULL AND actor_type = 'user'
            AND actor_user_id IS NOT NULL AND created_by IS NOT NULL AND created_by = actor_user_id
            AND visibility IS NOT NULL AND visibility = 'internal'
            AND progression_direction IS NOT NULL AND progression_direction = 'not_applicable'
            AND description IS NULL AND mileage IS NULL
            AND actor_authority IS NOT NULL
            AND ((event_type = 'stewardship.transferred' AND actor_authority = 'owner')
                 OR (event_type = 'stewardship.reassigned' AND actor_authority IN ('advisor', 'administrator')))
        )
    """)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        return
    if bind.execute(sa.text("SELECT count(*) FROM vehicle_events WHERE subject_type = 'vehicle_ownership' OR event_type IN ('stewardship.transferred', 'stewardship.reassigned')")).scalar():
        raise RuntimeError("Preserve stewardship events before destructive downgrade.")
    op.drop_constraint(CONTRACT, "vehicle_events", type_="check")
    op.drop_constraint(PAIR, "vehicle_events", type_="check")
    op.create_check_constraint(PAIR, "vehicle_events", _canonical_pair_condition(include_service=True))
