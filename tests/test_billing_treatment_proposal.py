import copy
import pytest
from services.billing_treatment_proposal import validate_proposal, proposal_digest


def proposal():
    return {"assessment_id": 1, "revision": 1, "options": [
        {"code": "A", "title": "Restore steering", "items": [
            {"finding_id": 2, "category": "labour", "priority": "essential",
             "description": "Inspect steering assembly"}]}]}


def test_valid_and_stable():
    p = proposal()
    result = validate_proposal(p, allowed_finding_ids={2})
    assert result == p
    assert proposal_digest(result) == proposal_digest(copy.deepcopy(result))
    result["revision"] = 2
    assert proposal_digest(result) != proposal_digest(p)


@pytest.mark.parametrize("field,value", [
    ("unit_price", 100), ("total", 100), ("status", "approved"),
    ("created_by", "admin"), ("vat", 7.5), ("payment", 100)])
def test_reject_financial_fields(field, value):
    p = proposal()
    p["options"][0]["items"][0][field] = value
    with pytest.raises(ValueError):
        validate_proposal(p, allowed_finding_ids={2})


def test_reject_foreign_finding():
    with pytest.raises(ValueError):
        validate_proposal(proposal(), allowed_finding_ids={3})


def test_duplicate_option():
    p = proposal()
    p["options"].append(copy.deepcopy(p["options"][0]))
    with pytest.raises(ValueError):
        validate_proposal(p, allowed_finding_ids={2})


def test_boolean_reference():
    p = proposal()
    p["assessment_id"] = True
    with pytest.raises(ValueError):
        validate_proposal(p, allowed_finding_ids={2})
