import copy
import pytest
from sqlalchemy import create_engine, select, func, event
from services.billing_proposal_persistence import metadata, proposals, persist_proposal, ProposalConflict


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    @event.listens_for(engine, "connect")
    def configure(dbapi, record):
        dbapi.isolation_level = None
    @event.listens_for(engine, "begin")
    def begin(connection):
        connection.exec_driver_sql("BEGIN")
    metadata.create_all(engine)
    yield engine
    engine.dispose()


def payload():
    return {"assessment_id": 1, "revision": 1, "options": [
        {"code": "A", "title": "Steering", "items": [
            {"finding_id": 2, "category": "labour", "priority": "essential",
             "description": "Inspect steering"}]}]}


def submit(conn, p):
    return persist_proposal(conn, p, owner_id=3, vehicle_id=4, actor_id=5,
                            allowed_finding_ids={2})


def count(conn):
    return conn.execute(select(func.count()).select_from(proposals)).scalar_one()


def test_retry(engine):
    with engine.begin() as conn:
        first = submit(conn, payload())
        assert submit(conn, payload()) == first
        assert count(conn) == 1


def test_conflict(engine):
    with engine.begin() as conn:
        submit(conn, payload())
        changed = copy.deepcopy(payload())
        changed["options"][0]["title"] = "Changed"
        with pytest.raises(ProposalConflict):
            submit(conn, changed)
        assert count(conn) == 1


def test_rollback(engine):
    with pytest.raises(RuntimeError):
        with engine.begin() as conn:
            submit(conn, payload())
            raise RuntimeError("abort")
    with engine.connect() as conn:
        assert count(conn) == 0


def test_foreign_finding(engine):
    p = payload()
    p["options"][0]["items"][0]["finding_id"] = 99
    with engine.begin() as conn:
        with pytest.raises(ValueError):
            submit(conn, p)
        assert count(conn) == 0
