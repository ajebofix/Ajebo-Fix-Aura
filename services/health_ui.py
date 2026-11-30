def map_health_to_ui(health):
    """
    Converts internal health engine output
    into calm, human-facing UI state.
    """

    status = health.get("health_status")

    if status == "healthy":
        return {
            "ui_color": "green",
            "ui_label": "Stable",
            "reassurance_copy": (
                "Stable based on available records, not a live assessment."
            ),
        }

    if status in ("attention", "monitor"):
        return {
            "ui_color": "amber",
            "ui_label": "Under Observation",
            "reassurance_copy": (
                "Available records warrant observation or professional review."
            ),
        }

    return {
        "ui_color": "red",
        "ui_label": "Needs Attention",
        "reassurance_copy": (
            "Professional attention is recommended based on available records."
        ),
    }
