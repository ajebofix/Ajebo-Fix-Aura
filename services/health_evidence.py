"""Conservative eligibility guard for the existing record-based health engine.

This initial slice is intentionally not a full assessment or freshness policy.
It never upgrades a status and does not convert missing evidence into criticality.
"""


def apply_reassurance_guard(
    status: str, *, has_finalized_assessment: bool, has_open_concerns: bool
) -> tuple[str, str | None]:
    """Prevent a reassuring label from absence of evidence or open concerns."""
    if status != "healthy":
        return status, None
    if not has_finalized_assessment:
        return "attention", "No finalized professional assessment is recorded."
    if has_open_concerns:
        return "attention", "Reported concerns remain unresolved."
    return status, None
