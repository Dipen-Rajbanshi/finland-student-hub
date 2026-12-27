import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "app" / "templates" / "index.html"


def test_template_stays_ascii_and_contains_no_lost_glyphs():
    text = TEMPLATE.read_bytes().decode("ascii")
    assert "???" not in text
    assert "Study in Finland &middot; Guided companion" in text
    assert "class=\"stage-overview\"" in text
    assert "Study in Finland at a glance" in text
    assert "Study in Finland: the complete guide" in text
    assert '"guide-stage"' in text and 'id="guide-stage-1"' in text and 'id="guide-stage-5"' in text
    assert "function openGuideStage" in text
    assert "Joint application" in text and "Separate application" in text
    assert "Nordic Aurora redesign" in text
    # Journey checklist UI is retired in favour of the complete Home overview.
    assert 'id="tab-journey"' not in text
    assert 'data-tab="journey"' not in text
    assert "function renderJourney()" not in text


def test_schools_and_release_ui_hooks_are_present():
    text = TEMPLATE.read_text(encoding="ascii")
    for required in [
        'id="type-chips"',
        'id="school-select"',
        'id="courses-grid"',
        'id="courses-toolbar"',
        'id="programme-modal"',
        'id="programme-modal-body"',
        'id="app-footer"',
        "async function loadCoursesForSchool",
        "function scrollToCourseSection",
        "function openProgramme",
        "function renderProgrammeDetail",
        "function renderAppMeta",
        "function onSchoolSelect",
        "function renderMajorExplorer",
        "function renderMajorCourse",
        "function selectMajor",
        "function selectMajor(id)",
        'fetch(`/api/meta`)',
        'fetch(`/api/haaga/pilot`)',
    ]:
        assert required in text, required


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed on this machine")
def test_frontend_check_script_passes_with_node():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_frontend.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS frontend checks" in result.stdout
