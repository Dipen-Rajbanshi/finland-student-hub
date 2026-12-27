import json

from scripts.seed_db import SEED_PATH

PILOT_PATH = SEED_PATH.with_name("haaga_itbba_pilot.json")


def test_haaga_itbba_pilot_snapshot_is_verified_individual_course_data():
    payload = json.loads(PILOT_PATH.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["snapshot_date"] == "2026-12-27"
    assert payload["target_intake"] == "Autumn 2027"
    assert "not" in payload["scheduling_notice"].lower() and "autumn 2027" in payload["scheduling_notice"].lower()
    assert payload["institution"] == "Haaga-Helia University of Applied Sciences"
    assert payload["programme"]["code"] == "ITBBA"
    assert payload["source"]["listing_url"].startswith("https://opinto-opas.haaga-helia.fi/")
    courses = payload["courses"]
    implementations = [i for c in courses for i in c["implementations"]]
    assert len(courses) == 91
    assert len(implementations) == 144
    assert len({c["code"] for c in courses}) == len(courses)
    assert len({i["id"] for i in implementations}) == len(implementations)
    for course in courses:
        assert course["title"] and course["credits"]
        assert course["language"] == "English"
        assert course["official_url"] == f"https://opinto-opas.haaga-helia.fi/course/{course['code']}?lang=en"
        assert course["implementations"]
    for implementation in implementations:
        assert implementation["language"] == "English"
        assert implementation["start_date"] <= implementation["end_date"]
        assert implementation["end_date"] >= "2026-12-27"
        assert implementation["study_mode"] in {"Contact teaching", "Online learning", "Blended learning"}
        assert implementation["enrolment_status"]
        assert implementation["official_url"].startswith("https://opinto-opas.haaga-helia.fi/realization/")


def test_known_english_itbba_course_examples_are_present():
    payload = json.loads(PILOT_PATH.read_text(encoding="utf-8"))
    by_code = {c["code"]: c for c in payload["courses"]}
    software = by_code["SOF001IT1AE"]
    assert software["title"] == "Introduction to Software Development"
    assert software["credits"] == "5 cr"
    assert len(software["implementations"]) >= 2
    assert "ICI001IT1AE" in by_code  # Introduction to ICT Infrastructure and Cloud Services
    assert "DIG001IT1AE" in by_code  # Introduction to Digital Services
