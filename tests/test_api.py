import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.services import rag
from app.services.rate_limit import SlidingWindowLimiter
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
    monkeypatch.setattr(main_module, "chat_limiter", SlidingWindowLimiter(limit=12, window_seconds=60))
    with TestClient(main_module.app) as test_client:
        yield test_client


def test_home_page_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Finland Student Hub" in response.text
    assert "Study in Finland &middot; Guided companion" in response.text
    # Regression guard: lost encoding used to leave literal "?" icons in the UI.
    assert "???" not in response.text


def test_meta_endpoint_reports_app_version_and_catalogue_provenance(client):
    response = client.get("/api/meta")
    assert response.status_code == 200
    meta = response.json()
    assert meta["version"] == main_module.__version__ == "0.5.0"
    assert meta["catalogue"]["snapshot_date"] == "2026-12-26"
    assert meta["catalogue"]["institutions"] == 36
    assert meta["catalogue"]["programmes"] == 931
    assert len(meta["catalogue"]["checksum_sha256"]) == 64


def test_health_endpoint_reports_database_and_catalogue_readiness(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    health = response.json()
    assert health["status"] == "ok"
    assert health["version"] == "0.5.0"
    assert health["database"] == "ok"
    assert health["universities"] == 36
    assert health["programmes"] == 931
    assert health["catalogue_snapshot"] == "2026-12-26"
    assert health["ai_mode"] in {"grounded-fallback", "ollama-if-available"}
    assert response.headers["Cache-Control"] == "no-store"


def test_production_security_headers_are_applied(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in response.headers["Permissions-Policy"]
    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "fonts.googleapis.com" in csp and "fonts.gstatic.com" in csp


def test_serverless_style_database_is_created_on_demand(tmp_path, monkeypatch):
    runtime_db = tmp_path / "ephemeral" / "app.db"
    monkeypatch.setattr(main_module, "DB_PATH", runtime_db)
    assert not runtime_db.exists()
    with main_module.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM programmes").fetchone()[0] == 931
        assert conn.execute("SELECT COUNT(*) FROM universities").fetchone()[0] == 36
    assert runtime_db.exists()


def test_partial_runtime_database_is_rebuilt_atomically(tmp_path, monkeypatch):
    runtime_db = tmp_path / "shared" / "app.db"
    runtime_db.parent.mkdir(parents=True)
    # Simulate a damaged database left by an older, non-atomic cold-start seed.
    broken = sqlite3.connect(runtime_db)
    try:
        broken.execute("CREATE TABLE universities (id INTEGER PRIMARY KEY, name TEXT)")
        broken.commit()
    finally:
        broken.close()
    monkeypatch.setattr(main_module, "DB_PATH", runtime_db)
    assert not main_module._database_is_ready(runtime_db)

    with main_module.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM universities").fetchone()[0] == 36
        assert conn.execute("SELECT COUNT(*) FROM programmes").fetchone()[0] == 931
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"

    assert main_module._database_is_ready(runtime_db)
    assert list(runtime_db.parent.glob("*.tmp")) == []


def test_haaga_pilot_endpoint_returns_individual_course_implementations(client):
    response = client.get("/api/haaga/pilot")
    assert response.status_code == 200
    payload = response.json()
    assert payload["institution"] == "Haaga-Helia University of Applied Sciences"
    assert payload["target_intake"] == "Autumn 2027"
    assert "latest officially published" in payload["scheduling_notice"].lower()
    assert len(payload["courses"]) == 91
    assert sum(len(course["implementations"]) for course in payload["courses"]) == 144
    assert len(payload["majors"]) == 4
    assert {major["name"] for major in payload["majors"]} == {"Software Development", "ICT and Business", "Digital Services", "ICT Infrastructures and Cloud Services"}
    assert all(i["language"] == "English" for course in payload["courses"] for i in course["implementations"])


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


def test_universities_endpoint_lists_every_institution_with_programme_counts(client):
    response = client.get("/api/universities")
    assert response.status_code == 200
    universities = response.json()["universities"]

    assert len(universities) == 36
    assert sorted(u["id"] for u in universities) == list(range(1, 37))
    assert sum(u["institution_type"] == "uas" for u in universities) == 23
    assert sum(u["institution_type"] == "university" for u in universities) == 13
    assert sum(u["programme_count"] for u in universities) == 931
    assert all(u["programme_count"] >= 1 for u in universities)
    assert all(u["name"] and u["short_name"] and u["city"] for u in universities)
    assert all(u["website_url"].startswith("https://") for u in universities)
    assert all(u["last_verified"] == "2026-12-26" for u in universities)

    by_short = {u["short_name"]: u for u in universities}
    assert by_short["Haaga-Helia"]["programme_count"] == 20
    assert by_short["Metropolia"]["programme_count"] == 57
    assert by_short["Aalto"]["programme_count"] == 120
    assert by_short["Aalto"]["city"] == "espoo"
    assert by_short["TUNI"]["institution_type"] == "university"
    assert by_short["TAMK"]["institution_type"] == "uas"
    assert by_short["Diak"]["programme_count"] == 2
    assert by_short["HÅ"]["name"] == "Högskolan på Åland"
    assert by_short["Åbo Akademi"]["website_url"] == "https://www.abo.fi/en"

    uas = client.get("/api/universities", params={"institution_type": "uas"}).json()["universities"]
    research = client.get("/api/universities", params={"institution_type": "university"}).json()["universities"]
    assert len(uas) == 23 and {u["institution_type"] for u in uas} == {"uas"}
    assert len(research) == 13 and {u["institution_type"] for u in research} == {"university"}
    assert sum(u["programme_count"] for u in uas) == 468
    assert sum(u["programme_count"] for u in research) == 463


def test_programmes_include_description_official_link_and_institution(client):
    programmes = client.get("/api/programmes").json()["programmes"]
    assert len(programmes) == 931
    assert len({p["oid"] for p in programmes}) == 931
    assert all(p["university_name"] and p["short_name"] and p["institution_type"] for p in programmes)
    assert all(p["description"] and len(p["description"]) <= 281 for p in programmes)
    assert all(p["source_url"] == f"https://opintopolku.fi/konfo/en/toteutus/{p['oid']}" for p in programmes)
    assert all(p["last_verified"] == "2026-12-26" for p in programmes)
    assert all(p["credits"] is None or isinstance(p["credits"], int) for p in programmes)
    assert {p["degree_level"] for p in programmes} == {"bachelor", "master", "bachelor_master"}

    # The old demo-only fields are gone; language is always English by construction.
    assert "language" not in programmes[0] and "field" not in programmes[0] and "application_route" not in programmes[0]

    by_oid = {p["oid"]: p for p in programmes}
    aviation = by_oid["1.2.246.562.17.00000000000000010027"]
    assert aviation["university_id"] == 1
    assert aviation["title"] == "Bachelor of Business Administration, Aviation Business"
    assert aviation["degree_level"] == "bachelor"
    assert aviation["credits"] == 210
    assert aviation["description"].startswith("Aviation is a unique, continuously developing industry")


def test_programme_filters_cover_type_level_institution_and_search(client):
    def get(**params):
        return client.get("/api/programmes", params=params).json()["programmes"]

    assert len(get(institution_type="uas")) == 468
    assert len(get(institution_type="university")) == 463
    assert len(get(degree_level="bachelor")) == 294
    assert len(get(degree_level="master")) == 573
    assert len(get(degree_level="bachelor_master")) == 64

    uas_masters = get(institution_type="uas", degree_level="master")
    assert len(uas_masters) == 183
    assert {p["institution_type"] for p in uas_masters} == {"uas"}
    assert {p["degree_level"] for p in uas_masters} == {"master"}

    research_bachelors = get(institution_type="university", degree_level="bachelor")
    assert len(research_bachelors) == 9
    assert {p["institution_type"] for p in research_bachelors} == {"university"}

    haaga = get(university_id=1)
    assert len(haaga) == 20
    assert {p["university_id"] for p in haaga} == {1}
    assert {p["university_name"] for p in haaga} == {"Haaga-Helia University of Applied Sciences"}
    assert "Bachelor of Business Administration, Aviation Business" in {p["title"] for p in haaga}

    # Institution, level and search filters combine.
    haaga_masters = get(university_id=1, degree_level="master")
    assert len(haaga_masters) == 10 and {p["university_id"] for p in haaga_masters} == {1}

    aalto_combined = get(university_id=5, degree_level="bachelor_master")
    assert aalto_combined and {p["university_id"] for p in aalto_combined} == {5}

    # Search covers title, description, short/full institution name and city, case-insensitively.
    assert len(get(q="  metropolia  ")) == 57
    assert len(get(q="BIOTECHNOLOGY")) == 5
    assert len(get(q="ESPOO")) == 120
    metropolia_hits = get(q="  metropolia  ")
    assert {p["university_name"] for p in metropolia_hits} == {"Metropolia University of Applied Sciences"}
    assert get(q="no-such-programme") == []
    assert len(get(q="   ")) == 931
    assert get(institution_type="uas", degree_level="bachelor_master") == []
    assert get(university_id=26) and len(get(university_id=26)) == 1


def test_programme_list_stays_light_and_detail_endpoint_returns_full_official_information(client):
    listed = client.get("/api/programmes", params={"university_id": 1}).json()["programmes"]
    assert len(listed) == 20
    assert all("details" not in p and "details_json" not in p for p in listed)

    oid = "1.2.246.562.17.00000000000000010027"
    response = client.get(f"/api/programmes/{oid}")
    assert response.status_code == 200
    programme = response.json()["programme"]
    assert programme["oid"] == oid
    assert programme["title"] == "Bachelor of Business Administration, Aviation Business"
    assert programme["university_name"] == "Haaga-Helia University of Applied Sciences"
    assert programme["credits"] == 210
    assert programme["duration_months"] == 42
    assert programme["source_url"] == f"https://opintopolku.fi/konfo/en/toteutus/{oid}"
    assert "details_json" not in programme

    details = programme["details"]
    assert len(details["overview"]) >= 4
    assert details["overview"][0].startswith("Aviation is a unique, continuously developing industry")
    assert len(" ".join(details["overview"])) > len(programme["description"])
    section_titles = [section["title"] for section in details["sections"]]
    assert section_titles == [
        "Structure of studies",
        "Specialisations",
        "Career opportunities",
        "Internationalisation",
        "Co-operation with other parties",
        "Thesis",
        "Further study opportunities",
    ]
    assert all(section["paragraphs"] for section in details["sections"])
    assert details["study_modes"] == ["Contact teaching", "Online teaching"]
    assert details["study_times"] == ["Day time teaching"]
    assert details["tuition"] and "tuition fee" in " ".join(details["tuition"]).lower()
    assert details["scholarships"]
    assert "sales manager" in details["career_titles"]
    assert "Aviation business" in details["keywords"]
    assert details["record_updated"]

    missing = client.get("/api/programmes/1.2.246.562.17.99999999999999999999")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Programme not found"


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/api/journey", {"residency": "uk"}),
        ("/api/deadlines", {"residency": "uk"}),
        ("/api/programmes", {"institution_type": "college"}),
        ("/api/programmes", {"degree_level": "phd"}),
        ("/api/programmes", {"university_id": "abc"}),
        ("/api/programmes", {"university_id": 0}),
        ("/api/universities", {"institution_type": "college"}),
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


def test_chat_uses_per_request_vercel_oidc_token_for_hosted_generation(client, monkeypatch):
    seen_credentials = []

    def fake_gateway(question, residency, chunks, credential):
        seen_credentials.append(credential)
        return "This is a newly generated, grounded answer [1]."

    def local_must_not_run(*args):
        raise AssertionError("Production should use the hosted gateway when OIDC is present")

    monkeypatch.setattr(rag, "_call_ai_gateway", fake_gateway)
    monkeypatch.setattr(rag, "_call_ollama", local_must_not_run)
    headers = {"x-vercel-oidc-token": "ephemeral-request-token"}
    payload = {"question": FUNDS_QUESTION, "residency": "non_eu"}

    health = client.get("/api/health", headers=headers).json()
    assert health["ai_mode"] == f"gateway:{rag.AI_GATEWAY_MODEL}"

    response = client.post("/api/chat", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["model"] == rag.AI_GATEWAY_MODEL
    assert data["model"] != "fallback-kb"
    assert data["cached"] is False
    assert data["answer"] == "This is a newly generated, grounded answer [1]."
    assert len(data["citations"]) == 1
    assert data["citations"][0]["topic"] == "migri_funds"
    assert seen_credentials == ["ephemeral-request-token"]
    assert "ephemeral-request-token" not in response.text
    assert "ephemeral-request-token" not in str(health)

    again = client.post("/api/chat", json=payload, headers={"x-vercel-oidc-token": "rotated-token"}).json()
    assert again["cached"] is True
    assert again["model"] == rag.AI_GATEWAY_MODEL
    assert again["answer"] == data["answer"]
    assert len(seen_credentials) == 1


def test_chat_rate_limit_returns_429_with_retry_after(client, monkeypatch):
    monkeypatch.setattr(main_module, "chat_limiter", SlidingWindowLimiter(limit=2, window_seconds=60))
    monkeypatch.setattr(rag, "_call_ollama", lambda q, r, c: "Model says hello [1].")
    payload = {"question": FUNDS_QUESTION, "residency": "non_eu"}

    assert client.post("/api/chat", json=payload).status_code == 200
    assert client.post("/api/chat", json=payload).status_code == 200
    blocked = client.post("/api/chat", json=payload)
    assert blocked.status_code == 429
    assert "Too many questions just now" in blocked.json()["detail"]
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60


def test_health_reports_gateway_mode_only_when_authenticated_request_can_use_it(client):
    local = client.get("/api/health").json()
    remote = client.get("/api/health", headers={"x-vercel-oidc-token": "test-oidc"}).json()
    assert local["ai_mode"] != f"gateway:{rag.AI_GATEWAY_MODEL}"
    assert remote["ai_mode"] == f"gateway:{rag.AI_GATEWAY_MODEL}"
