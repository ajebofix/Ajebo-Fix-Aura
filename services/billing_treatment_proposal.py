"""Technical-only proposal contract; no financial writes or authorization grants."""
import hashlib
import json

CATEGORIES = frozenset(("parts", "labour", "subcontracted", "logistics"))
PRIORITIES = frozenset(("essential", "optional"))


def _keys(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError("Unexpected or missing proposal fields")


def _positive(value):
    if type(value) is not int or not 0 < value <= 2147483647:
        raise ValueError("Invalid reference")
    return value


def _description(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError("Invalid description")
    if any(ord(c) < 32 for c in value):
        raise ValueError("Invalid description characters")
    return value.strip()


def validate_proposal(payload, *, allowed_finding_ids):
    """Caller must independently authorize assessment, ownership and findings."""
    _keys(payload, ("assessment_id", "revision", "options"))
    assessment = _positive(payload["assessment_id"])
    revision = _positive(payload["revision"])
    options = payload["options"]
    if not isinstance(options, list) or not 1 <= len(options) <= 3:
        raise ValueError("Invalid options")
    normalized = []
    seen = set()
    allowed = set(allowed_finding_ids)
    for option in options:
        _keys(option, ("code", "title", "items"))
        code = option["code"]
        if not isinstance(code, str) or code not in ("A", "B", "C") or code in seen:
            raise ValueError("Invalid or duplicate option")
        seen.add(code)
        items = option["items"]
        if not isinstance(items, list) or not 1 <= len(items) <= 40:
            raise ValueError("Invalid items")
        rows = []
        for item in items:
            _keys(item, ("finding_id", "category", "priority", "description"))
            finding = _positive(item["finding_id"])
            if finding not in allowed:
                raise ValueError("Finding outside authorized assessment")
            category, priority = item["category"], item["priority"]
            if not isinstance(category, str) or category not in CATEGORIES:
                raise ValueError("Invalid category")
            if not isinstance(priority, str) or priority not in PRIORITIES:
                raise ValueError("Invalid priority")
            rows.append(dict(finding_id=finding, category=category, priority=priority,
                             description=_description(item["description"])))
        normalized.append(dict(code=code, title=_description(option["title"]), items=rows))
    return dict(assessment_id=assessment, revision=revision, options=normalized)


def proposal_digest(validated):
    """Digest for conflict detection, not an authorization token."""
    return hashlib.sha256(json.dumps(validated, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("utf-8")).hexdigest()
