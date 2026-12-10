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
    assert "--pulse-period:2.8s;--pulse-repeats:1" in css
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
    assert "--pulse-period:3.6s;--pulse-repeats:2" in css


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
    assert "aura-professional-command" in read("templates/admin/dashboard.html")
    assert "aura-access-layout" in read("templates/login.html")
    assert "demo-instrument" in read("templates/public/home.html")
    script = read("static/js/aura-signature-v3.js")
    assert "hashchange" in script
    assert "groupFor(location.hash)" in script
    assert "fetch(" not in script


def test_platform_design_covers_every_base_screen():
    import re
    from jinja2 import Environment
    layouts = {"cockpit", "form", "directory", "detail", "finance", "security", "document", "conversation"}
    env = Environment()
    covered = []
    for path in (ROOT / "templates").rglob("*.html"):
        source = path.read_text()
        env.parse(source)
        if not re.search(r'{%\s*extends\s+["\']base.html["\']\s*%}', source):
            continue
        assert "{% block aura_area %}" in source, path
        match = re.search(r"{% block aura_layout %}(\w+){% endblock %}", source)
        assert match and match.group(1) in layouts, path
        covered.append(path)
    assert len(covered) >= 88
    assert "aura-signature-platform.css" in read("templates/base.html")
    sharing = read("templates/sharing/page.html")
    assert "aura-sharing-signature" in sharing
    assert 'aura_pulse("once")' in sharing
    assert "noindex,nofollow,noarchive" in sharing
    css = read("static/css/aura-signature-platform.css")
    assert "@media screen" in css
    assert 'data-aura-layout=document' in css


def test_motion_loads_every_shell_and_preserves_record_truth():
    for name in ("base.html", "public/home.html", "sharing/page.html"):
        template = read("templates/" + name)
        assert "aura-signature-motion.css" in template
        assert "aura-signature-motion.js" in template
    health = read("templates/partials/health_overview.html")
    assert 'class="aura-health-sweep" pathLength="100"' in health
    assert "Recorded care status · not live telemetry" in health
    assert 'health.label or "Not yet assessed"' in health
    css = read("static/css/aura-signature-motion.css")
    assert "@media screen" in css
    assert "prefers-reduced-motion:reduce" in css
    assert "data-aura-layout=document" in css
    assert ".historical-analysis-overlay.is-active" in read("static/css/aura-pulse.css")
    assert ".rina-shell:not([data-busy=true])" in css
    assert "animation-play-state:paused" in css
    assert 'aura_pulse("busy")' in read("templates/historical_ingestion/_analysis_overlay.html")
    script = read("static/js/aura-signature-motion.js")
    for forbidden in ("fetch(", "XMLHttpRequest", "preventDefault(", "setTimeout(", "innerHTML", "localStorage"):
        assert forbidden not in script


def test_motion_observer_runtime_is_progressive_and_respects_preferences():
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is unavailable")
    subprocess.run(
        [node, str(ROOT / "tests" / "aura_motion_runtime.cjs")],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )



def test_signature_motion_polish_preserves_truth_and_bounded_choreography():
    pulse = read("static/css/aura-pulse.css")
    macro = read("templates/components/aura_pulse.html")
    assert "aura-metal-reflection" in pulse
    assert "aura-pulse-reply" in pulse
    assert "aura-pulse-metal--silver" in macro
    assert "aura-pulse-metal--blue" in macro
    assert "--pulse-repeats:infinite" in pulse
    rina = read("templates/components/rina_chat.html")
    assert 'responseReceived = typeof data.reply === "string" && Boolean(data.reply.trim())' in rina
    assert 'shell.dataset.motionPhase = phase' in rina
    assert 'responseReceived = false;' in rina
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in rina
    base = read("templates/base.html")
    assert "DOMContentLoaded', clearLoading" in base
    assert "pointer-events:none" in base
    css = read("static/css/aura-signature-motion.css")
    for marker in ("aura-cockpit-arrive", "135ms", "aura-navigation-trace", "aura-bezel-sweep", "aura-message-arrive"):
        assert marker in css
    assert "aura-health-ring-reflection" in read("templates/partials/health_overview.html")
