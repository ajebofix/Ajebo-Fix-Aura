"""F13 policy tests: pure synthetic data; no external provider or real records."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import json

import pytest

from services.vehicle_sharing_policy import (
    disclosure_projection, expiration_at, grant_state, issue_secret,
    matches_secret, snapshot_digest,
)


def example():
    car = SimpleNamespace(brand="Mercedes-Benz", model="GLK 350", year=2013,
                          vin="AURASTAGEF0500001", current_mileage=127000,
                          plate_number="PRIVATE PLATE")
    finding = {"category": "assessment", "title": "Finalized professional assessment",
               "finding": "Engine: Critical", "verification": "Professional finding",
               "reviewed_at": "2026-11-24T10:00:00", "source_label": "Professional assessment record",
               "object_key": "PRIVATE KEY", "record_anchor": "PRIVATE ANCHOR",
               "private_note": "PRIVATE RATIONALE"}
    health = {"health_status": "attention", "last_assessed_at": "2026-11-28T14:00:00",
              "evidence_freshness": "review_required", "health_score": 20,
              "generated_at": "2026-12-01T00:00:00", "private_note": "PRIVATE NOTE",
              "assessment_trace": {"groups": [
                  {"key": "maintenance_missing", "reason": "No maintenance history on record", "records": []},
                  {"key": "conflict", "reason": "Conflicting evidence requires review",
                   "records": [finding, dict(finding, finding="Engine: Healthy"),
                               {"category": "document", "title": "PRIVATE DOCUMENT"}]},
                  {"key": "repair", "reason": "Post-repair outcome verification remains outstanding.",
                   "records": [{"category": "repair", "finding": "Work completed",
                                "verification": "Recorded work — not proof of resolution"}]},
              ]}}
    return car, health


@pytest.mark.parametrize("purpose", ["mechanic", "buyer"])
def test_mandatory_trace_and_privacy(purpose):
    car, health = example()
    result = disclosure_projection(car, health, purpose)
    encoded = json.dumps(result)
    assert result["assessment"]["status"] == "Under Observation"
    assert result["vehicle"]["vin_suffix"] == "0001"
    assert result["assessment"]["incomplete"]
    assert result["assessment"]["groups"][0]["missing"]
    assert "Engine: Critical" in encoded and "Engine: Healthy" in encoded
    assert "not proof of resolution" in encoded
    assert "Post-repair outcome verification remains outstanding" in encoded
    for forbidden in ("PRIVATE", car.vin, "health_score", "record_anchor", "object_key"):
        assert forbidden not in encoded


def test_projection_digest_changes_only_when_disclosure_changes():
    car, health = example()
    original = snapshot_digest(disclosure_projection(car, health, "buyer"))
    health["generated_at"] = "2026-12-02T00:00:00"
    assert snapshot_digest(disclosure_projection(car, health, "buyer")) == original
    health["assessment_trace"]["groups"][1]["records"][0]["finding"] = "Engine: Requires attention"
    assert snapshot_digest(disclosure_projection(car, health, "buyer")) != original
    with pytest.raises(ValueError):
        disclosure_projection(car, health, "custom")
    del health["assessment_trace"]
    with pytest.raises(ValueError):
        disclosure_projection(car, health, "buyer")


def test_random_credential_and_expiry():
    a, digest = issue_secret()
    b, _ = issue_secret()
    assert a != b and a not in digest and len(digest) == 64
    assert matches_secret(a, digest) and not matches_secret(b, digest)
    assert not matches_secret("guess", digest)
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert expiration_at(now, 24) == datetime(2026, 12, 2)
    with pytest.raises(ValueError):
        expiration_at(now, 999)


def test_grant_invalidates_on_transfer_expiry_revocation_and_change():
    now = datetime(2026, 12, 1)
    params = dict(now=now, expires_at=now + timedelta(hours=24), revoked_at=None,
                  ownership_id=10, owner_id=1, active_ownerships=[(10, 1)],
                  recipient_id=2, recipient_active=True, recipient_verified=True,
                  stored_digest="a", current_digest="a")
    assert grant_state(**params) == "active"
    assert grant_state(**dict(params, now=params["expires_at"])) == "expired"
    assert grant_state(**dict(params, revoked_at=now)) == "revoked"
    assert grant_state(**dict(params, active_ownerships=[(11, 1)])) == "invalidated"
    assert grant_state(**dict(params, active_ownerships=[(10, 1), (11, 3)])) == "invalidated"
    assert grant_state(**dict(params, recipient_verified=False)) == "invalidated"
    assert grant_state(**dict(params, current_digest="b")) == "superseded"
