"""Persistence primitive; caller must authorize all references before invocation.

The caller owns the transaction. No Billing calls or financial mutations.
"""
from sqlalchemy import Table, Column, Integer, String, JSON, MetaData, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from services.billing_treatment_proposal import validate_proposal, proposal_digest

metadata = MetaData()
proposals = Table(
    "billing_treatment_proposals", metadata,
    Column("id", Integer, primary_key=True),
    Column("assessment_id", Integer, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("owner_id", Integer, nullable=False),
    Column("vehicle_id", Integer, nullable=False),
    Column("requested_by", Integer, nullable=False),
    Column("digest", String(64), nullable=False),
    Column("payload", JSON, nullable=False),
    UniqueConstraint("assessment_id", "revision", "owner_id", "vehicle_id",
                     name="uq_billing_proposal_source"),
)


class ProposalConflict(ValueError):
    pass


def persist_proposal(connection, payload, *, owner_id, vehicle_id, actor_id,
                     allowed_finding_ids):
    """Persist or return the original request ID; never commit the outer transaction.

    Requires an authorized, current owner/vehicle/assessment context and
    READ COMMITTED isolation on PostgreSQL. Not a public route.
    """
    for value in (owner_id, vehicle_id, actor_id):
        if type(value) is not int or not 0 < value <= 2147483647:
            raise ValueError("Invalid authorized context")
    clean = validate_proposal(payload, allowed_finding_ids=allowed_finding_ids)
    digest = proposal_digest(clean)
    key = dict(assessment_id=clean["assessment_id"], revision=clean["revision"],
               owner_id=owner_id, vehicle_id=vehicle_id)
    try:
        with connection.begin_nested():
            result = connection.execute(proposals.insert().values(
                **key, requested_by=actor_id, digest=digest, payload=clean))
            return result.inserted_primary_key[0]
    except IntegrityError:
        existing = connection.execute(select(proposals.c.id, proposals.c.digest)
                                      .filter_by(**key)).first()
        if existing is None:
            raise
        if existing.digest != digest:
            raise ProposalConflict("Proposal revision already submitted with different content")
        return existing.id
