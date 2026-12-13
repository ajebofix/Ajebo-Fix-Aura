import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from sqlalchemy import create_engine, select, func
from services.billing_proposal_persistence import metadata, proposals, persist_proposal, ProposalConflict

URL = os.environ.get("AURA_PROPOSAL_TEST_DATABASE")
pytestmark = pytest.mark.skipif(not URL, reason="Disposable PostgreSQL required")


@pytest.fixture
def engine():
    engine = create_engine(URL)
    with engine.connect() as conn:
        assert conn.dialect.name == "postgresql"
        assert conn.exec_driver_sql("select current_database()").scalar() == "aura_proposal_ci"
    metadata.create_all(engine)
    yield engine
    metadata.drop_all(engine)
    engine.dispose()


@pytest.mark.parametrize("conflicting", [False, True])
def test_concurrent_submission(engine, conflicting):
    barrier = Barrier(2, timeout=10)
    def submit(index):
        payload = {"assessment_id": 1, "revision": 1, "options": [
            {"code": "A", "title": "Steering" if not conflicting else str(index),
             "items": [{"finding_id": 2, "category": "labour",
                        "priority": "essential", "description": "Inspect steering"}]}]}
        try:
            with engine.begin() as conn:
                conn.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
                barrier.wait()
                return persist_proposal(conn, payload, owner_id=3, vehicle_id=4,
                                        actor_id=5, allowed_finding_ids={2})
        except ProposalConflict:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, [0, 1]))
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(proposals)).scalar_one() == 1
    if conflicting:
        assert results.count("conflict") == 1
    else:
        assert results[0] == results[1]
