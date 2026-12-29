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
    assert "Studying in Finland: a guide for international students." in text
    assert "What do you need help with?" in text
    assert text.count('class="help-card"') == 5
    for title in ["Find a degree in Finland", "Application guidelines", "Check if I need a residence permit", "Find student housing", "Register my address or check Kela"]:
        assert title in text
    assert 'id="tab-apply"' in text and 'id="deadlines-grid"' in text
    assert "https://dvv.fi/en/foreigner-registration" in text
    assert "https://www.kela.fi/students" in text
    assert "https://migri.fi/en/information-for-students" in text
    assert "function showHousingDirectory" in text
    assert "Joint application" in text and "Separate application" in text
    # Detailed application guidelines cover routes, exams, results, acceptance and enrolment.
    for required_guidance in [
        'id="guidelines-joint"', 'id="guidelines-separate"', 'id="guidelines-rolling"',
        'id="guidelines-prepare"', 'id="guidelines-exams"', 'id="guidelines-results"',
        'id="guidelines-accept"', 'id="guidelines-enrol"',
        "up to <strong>six study options</strong>", "100 EUR application fee",
        "You can accept only one offer of admission per academic term.",
        "register as a student", "International UAS Exam", "On a waiting list",
        "https://www.uasinfo.fi/international-uas-exam/",
        "https://opintopolku.fi/konfo/en/sivu/how-to-accept-an-offer-of-admission-in-joint-application-to-higher-education",
    ]:
        assert required_guidance in text, required_guidance
    assert "Nordic Aurora redesign" in text
    # Journey checklist UI is retired in favour of the complete Home overview.
    assert 'id="tab-journey"' not in text
    assert 'data-tab="journey"' not in text
    assert "function renderJourney()" not in text
    assert 'class="stage-overview"' not in text
    assert 'class="guide-stage"' not in text
    assert "Your journey starts here" not in text
    # Citizenship choice appears only in AI Chat, not before browsing.
    assert text.count('id="btn-non-eu"') == 1 and text.count('id="btn-eu"') == 1
    assert text.index('<!-- AI CHAT -->') < text.index('id="btn-non-eu"')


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
        "Share feedback",
        "issues/new",
        "AI generated",
        "Model temporarily unavailable",
        "Verified notes",
        "AI can make mistakes. Verify against the cited official source.",
        "Please don't enter passport numbers, identity codes, health or financial details.",
        "Hi! I'm Student Buddy.",
        "research universities and universities of applied sciences (UAS)",
        "English-taught degree programmes and courses",
        "the application process, entrance exams and results",
        "residence permit requirements",
        "Which universities offer business programmes?",
        "Which courses are in the Software Development major at ITBBA?",
        "Student Buddy is checking the verified notes...",
        "Sources used",
        "answer-meta",
        "chat-source-list",
        "Studyinfo - joint application",
        "Complete match from verified catalogue",
        "Catalogue search",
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
