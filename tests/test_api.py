import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.services import rag
from scripts.seed_db import seed

FUNDS_QUESTION = "How much money do I need for a Migri student permit?"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    seed(db_path=path)
    return path


@pytest.fixture
def client(db_path, monkeypatch):
    # Never touch the real data/app.db while testing.
    monkeypatch.setattr(main_module, "DB_PATH", db_path)
    with TestClient(main_module.app) as test_client:
        yield test_client


def test_home_page_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Finland Student Hub" in response.text
    assert "Helsinki Region &middot; Free MVP" in response.text
    # Regression guard: lost encoding used to leave literal "?" icons in the UI.
    assert "???" not in response.text


def test_journey_for_non_eu_student_is_filtered_and_in_stage_order(client):
    response = client.get("/api/journey", params={"residency": "non_eu", "city": "helsinki"})
    assert response.status_code == 200
    items = response.json()["items"]

    assert len(items) == 11
    assert {item["residency_scope"] for item in items} <= {"all", "non_eu"}
    titles = {item["title"] for item in items}
    assert "Apply for residence permit on Enter Finland" in titles
    assert "Register EU right of residence (if staying 3+ months)" not in titles

    assert list(dict.fromkeys(item["stage"] for item in items)) == [
        "apply",
        "immigration",
        "housing",
        "after_arrival",
    ]
    assert [(i["stage"], i["sort_order"]) for i in items] == [
        ("apply", 1),
        ("apply", 2),
        ("apply", 3),
        ("immigration", 1),
        ("immigration", 2),
        ("housing", 1),
        ("housing", 2),
        ("after_arrival", 1),
        ("after_arrival", 2),
        ("after_arrival", 3),
        ("after_arrival", 4),
    ]


def test_journey_for_eu_student_swaps_immigration_items(client):
    response = client.get("/api/journey", params={"residency": "eu"})
    assert response.status_code == 200
    items = response.json()["items"]

    assert len(items) == 10
    assert {item["residency_scope"] for item in items} <= {"all", "eu"}
    titles = {item["title"] for item in items}
    assert "Register EU right of residence (if staying 3+ months)" in titles
    assert "Apply for residence permit on Enter Finland" not in titles
    assert "Book embassy/VFS appointment for fingerprints" not in titles
    assert [(i["stage"], i["sort_order"]) for i in items if i["stage"] == "immigration"] == [("immigration", 1)]


def test_journey_defaults_to_non_eu_and_helsinki(client):
    default_items = client.get("/api/journey").json()["items"]
    explicit_items = client.get("/api/journey", params={"residency": "non_eu", "city": "helsinki"}).json()["items"]
    assert default_items == explicit_items


def test_journey_city_filter_excludes_other_cities(client):
    helsinki = client.get("/api/journey", params={"residency": "non_eu", "city": "helsinki"}).json()["items"]
    tampere = client.get("/api/journey", params={"residency": "non_eu", "city": "tampere"}).json()["items"]

    assert len(helsinki) == 11
    assert len(tampere) == 8
    assert {item["city_scope"] for item in tampere} <= {"all", "tampere"}
    tampere_titles = {item["title"] for item in tampere}
    assert "Apply for Hoas student housing (Helsinki region)" not in tampere_titles
    assert "Apply for Hoas student housing (Helsinki region)" in {item["title"] for item in helsinki}


def test_deadlines_are_sorted_and_filtered_by_residency(client):
    response = client.get("/api/deadlines", params={"residency": "non_eu"})
    assert response.status_code == 200
    deadlines = response.json()["deadlines"]

    assert len(deadlines) == 3
    assert [d["start_date"] for d in deadlines] == sorted(d["start_date"] for d in deadlines)
    assert deadlines[0]["label"] == "Spring 2027 Joint Application"
    assert {d["residency_scope"] for d in deadlines} <= {"all", "non_eu"}
    assert all(d["source_url"].startswith("https://") for d in deadlines)
    assert client.get("/api/deadlines", params={"residency": "eu"}).json()["deadlines"] == deadlines


def test_services_directory_lists_city_and_category_matches(client):
    all_services = client.get("/api/services", params={"city": "helsinki"}).json()["services"]
    assert len(all_services) == 10
    assert {s["city_scope"] for s in all_services} <= {"all", "helsinki"}

    health = client.get("/api/services", params={"city": "helsinki", "category": "health"}).json()["services"]
    assert {s["name"] for s in health} == {"YTHS / FSHS Student Health", "Kela"}
    assert [s["name"] for s in health] == sorted(s["name"] for s in health)

    immigration = client.get("/api/services", params={"category": "immigration"}).json()["services"]
    assert {s["name"] for s in immigration} == {"Migri (Finnish Immigration Service)", "DVV (Digital & Population Data)"}

    tampere = client.get("/api/services", params={"city": "tampere"}).json()["services"]
    assert len(tampere) == 8
    assert {s["city_scope"] for s in tampere} <= {"all", "tampere"}

    assert client.get("/api/services", params={"category": "does-not-exist"}).json()["services"] == []


def test_programmes_include_institution_and_support_filters(client):
    all_programmes = client.get("/api/programmes").json()["programmes"]
    assert len(all_programmes) == 8
    assert all(p["university_name"] and p["short_name"] and p["institution_type"] for p in all_programmes)

    uas = client.get("/api/programmes", params={"institution_type": "uas"}).json()["programmes"]
    assert len(uas) == 5
    assert {p["institution_type"] for p in uas} == {"uas"}

    university = client.get("/api/programmes", params={"institution_type": "university", "degree_level": "master"}).json()["programmes"]
    assert len(university) == 2
    assert {p["institution_type"] for p in university} == {"university"}
    assert {p["degree_level"] for p in university} == {"master"}

    offered_by_metropolia = client.get("/api/programmes", params={"q": "  metropolia  "}).json()["programmes"]
    assert len(offered_by_metropolia) == 2
    assert {p["university_name"] for p in offered_by_metropolia} == {"Metropolia University of Applied Sciences"}

    # Search also covers title, field and city, and is case-insensitive.
    assert len(client.get("/api/programmes", params={"q": "ENGINEERING"}).json()["programmes"]) == 3
    assert len(client.get("/api/programmes", params={"q": "tampere"}).json()["programmes"]) == 1
    assert client.get("/api/programmes", params={"institution_type": "uas", "degree_level": "master"}).json()["programmes"] == []
    assert client.get("/api/programmes", params={"q": "no-such-programme"}).json()["programmes"] == []
    assert len(client.get("/api/programmes", params={"q": "   "}).json()["programmes"]) == 8


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/api/journey", {"residency": "uk"}),
        ("/api/deadlines", {"residency": "uk"}),
        ("/api/programmes", {"institution_type": "college"}),
        ("/api/programmes", {"degree_level": "phd"}),
    ],
)
def test_invalid_filter_values_are_rejected(client, path, params):
    assert client.get(path, params=params).status_code == 422


def test_chat_falls_back_to_knowledge_base_when_ollama_is_down_and_does_not_cache(client, db_path, monkeypatch):
    calls = []

    def unavailable(question, residency, chunks):
        calls.append(question)
        return None

    monkeypatch.setattr(rag, "_call_ollama", unavailable)

    response = client.post("/api/chat", json={"question": FUNDS_QUESTION, "residency": "non_eu"})

    assert response.status_code == 200
    data = response.json()
    assert data["model"] == "fallback-kb"
    assert data["cached"] is False
    assert data["question"] == FUNDS_QUESTION
    assert "EUR 9,600" in data["answer"]
    assert "https://migri.fi/en/information-for-students" in data["answer"]
    assert data["citations"][0]["topic"] == "migri_funds"
    assert data["citations"][0]["last_verified"] == "2026-12-25"

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM chat_cache").fetchone()[0] == 0
    finally:
        conn.close()

    # The next identical request asks the model again rather than replaying the fallback.
    again = client.post("/api/chat", json={"question": FUNDS_QUESTION, "residency": "non_eu"}).json()
    assert again["model"] == "fallback-kb"
    assert again["cached"] is False
    assert len(calls) == 2


def test_chat_serves_live_model_answer_from_cache(client, monkeypatch):
    calls = []

    def fake_model(question, residency, chunks):
        calls.append((question, residency, [c["topic"] for c in chunks]))
        return "Grounded answer with [1]."

    monkeypatch.setattr(rag, "_call_ollama", fake_model)
    payload = {"question": FUNDS_QUESTION, "residency": "non_eu"}

    first = client.post("/api/chat", json=payload).json()
    assert first["model"] == rag.OLLAMA_MODEL
    assert first["cached"] is False
    assert first["answer"] == "Grounded answer with [1]."
    assert calls[0][2][0] == "migri_funds"

    second = client.post("/api/chat", json=payload).json()
    assert second["model"] == rag.OLLAMA_MODEL
    assert second["cached"] is True
    assert second["answer"] == first["answer"]
    assert second["citations"] == first["citations"]
    assert len(calls) == 1


def test_chat_response_marks_recovers_after_ollama_comes_back(client, monkeypatch):
    state = {"online": False}
    calls = []

    def toggle_model(question, residency, chunks):
        calls.append(question)
        return "Fresh model answer." if state["online"] else None

    monkeypatch.setattr(rag, "_call_ollama", toggle_model)
    payload = {"question": "How do I register at DVV for a personal identity code?", "residency": "non_eu"}

    degraded = client.post("/api/chat", json=payload).json()
    assert degraded["model"] == "fallback-kb"
    assert degraded["cached"] is False

    state["online"] = True
    live = client.post("/api/chat", json=payload).json()
    assert live["model"] == rag.OLLAMA_MODEL
    assert live["cached"] is False
    assert live["answer"] == "Fresh model answer."

    cached = client.post("/api/chat", json=payload).json()
    assert cached["cached"] is True
    assert cached["answer"] == "Fresh model answer."
    assert len(calls) == 2


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": ""},
        {"question": "a"},
        {"question": "x" * 501},
        {"question": FUNDS_QUESTION, "residency": "us"},
        {"question": FUNDS_QUESTION, "residency": "EU"},
        {"question": None},
    ],
)
def test_chat_validates_request_payload(client, payload):
    assert client.post("/api/chat", json=payload).status_code == 422
