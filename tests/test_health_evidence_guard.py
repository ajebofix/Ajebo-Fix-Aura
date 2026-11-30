import pytest

from services.health_evidence import apply_reassurance_guard


@pytest.mark.parametrize(
    "status,assessed,open_concerns,expected",
    [
        ("healthy", False, False, "attention"),
        ("healthy", True, True, "attention"),
        ("healthy", False, True, "attention"),
        ("healthy", True, False, "healthy"),
        ("attention", False, False, "attention"),
        ("critical", False, False, "critical"),
    ],
)
def test_reassurance_guard(status, assessed, open_concerns, expected):
    actual, reason = apply_reassurance_guard(
        status,
        has_finalized_assessment=assessed,
        has_open_concerns=open_concerns,
    )
    assert actual == expected
    assert bool(reason) == (actual != status)
