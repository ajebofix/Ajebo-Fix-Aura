"""Guard the branded animation and the display-only cockpit release."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_pulse_uses_original_artwork_and_is_decorative():
    macro = read("templates/components/aura_pulse.html")
    assert "images/aura-icon-health.png" in macro
    assert 'aria-hidden="true"' in macro
    assert 'focusable="false"' in macro
    assert 'viewBox="0 0 590 510"' in macro
    assert 'pathLength="100"' in macro
    # Context-free macros must not retain request-bound ORM objects.
    for template in ("templates/base.html", "templates/public/home.html", "templates/components/rina_chat.html"):
        assert "import aura_pulse with context" not in read(template)


def test_motion_is_bounded_and_busy_state_is_real():
    css = read("static/css/aura-pulse.css")
    assert "2.8s ease-in-out 1 both" in css
    assert '.rina-shell[data-busy="true"] .aura-pulse--busy' in css
    assert "prefers-reduced-motion:reduce" in css
    assert "animation:none!important" in css
    assert 'aura_pulse("busy")' in read("templates/components/rina_chat.html")
    assert 'shell.dataset.busy = loading ? "true" : "false"' in read("templates/components/rina_chat.html")
    base = read("templates/base.html")
    assert 'aura_pulse("once")' in base
    assert "setTimeout(clearLoading, 6500)" in base
    assert 'aura_pulse("intro")' in read("templates/public/home.html")
    assert 'aura_pulse("intro")' in read("templates/dashboard.html")
    assert "4s ease-in-out 3 both" in css


def test_cockpit_remains_visual_only():
    cockpit = read("static/css/aura-signature-cockpit.css")
    assert "@media screen" in cockpit
    assert ".health-green" not in cockpit
    assert ".health-gold" not in cockpit
    assert ".health-red" not in cockpit
    assert "aura-signature-cockpit.css" in read("templates/base.html")
    assert "public-home-signature.css" in read("templates/public/home.html")


def test_signature_v3_is_structural_and_preserves_record_navigation():
    base = read("templates/base.html")
    assert "aura-signature-v3.css" in base
    assert "aura-signature-v3.js" in base
    dashboard = read("templates/dashboard.html")
    for marker in ("aura-command-summary", "aura-command-actions", "aura-owner-vehicle-deck"):
        assert marker in dashboard
    record = read("templates/car_detail.html")
    for group in ("identity", "health", "care", "history", "rina"):
        assert f'data-record-group="{group}"' in record
    assert "aura-record-show-all" in record
    assert "record-supporting-evidence" in record
    assert "aura-rina-workspace-grid" in read("templates/chat/workspace.html")
    assert "aura-garage-tile" in read("templates/cars/index.html")
    assert "aura-professional-banner" in read("templates/admin/dashboard.html")
    assert "aura-access-layout" in read("templates/login.html")
    assert "demo-instrument" in read("templates/public/home.html")
    script = read("static/js/aura-signature-v3.js")
    assert "hashchange" in script
    assert "groupFor(location.hash)" in script
    assert "fetch(" not in script
