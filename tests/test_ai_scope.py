import sqlite3

import pytest

from app.services import rag
from scripts.seed_db import seed


@pytest.fixture(scope="module")
def scoped_conn(tmp_path_factory):
    path = tmp_path_factory.mktemp("ai-scope") / "catalogue.db"
    seed(db_path=path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def test_seeded_knowledge_now_covers_applications_and_higher_education(scoped_conn):
    rows = scoped_conn.execute("SELECT topic, content, source_url, last_verified FROM kb_chunks ORDER BY id").fetchall()
    assert len(rows) == 13
    topics = {row[0] for row in rows}
    assert {
        "application_overview", "application_joint", "application_separate_rolling",
        "application_eligibility_fee", "application_entrance_exams", "application_results",
        "application_accept_enrol", "higher_education_overview",
    } <= topics


def test_application_question_retrieves_only_application_guides(scoped_conn):
    docs = rag.retrieve_chunks(scoped_conn, "How do I apply for a bachelor's degree?")
    assert len(docs) >= 4
    assert all(doc["doc_type"] == "guide" and doc["topic"].startswith("application_") for doc in docs)
    assert {doc["topic"] for doc in docs} >= {"application_overview", "application_joint", "application_eligibility_fee"}


def test_joint_application_question_gets_rules_and_deadline(scoped_conn):
    docs = rag.retrieve_chunks(scoped_conn, "What is joint application and how many options can I choose?")
    assert docs[0]["topic"] == "application_joint"
    assert "up to six study options" in docs[0]["content"]
    assert "7 January 2027" in docs[0]["content"]
    assert docs[0]["source_url"].startswith("https://opintopolku.fi/")


def test_university_question_retrieves_its_profile_and_full_programme_list(scoped_conn):
    docs = rag.retrieve_chunks(scoped_conn, "Tell me about Haaga-Helia University of Applied Sciences")
    assert len(docs) == 1
    assert docs[0]["doc_type"] == "university"
    assert docs[0]["topic"].startswith("Haaga-Helia")
    assert "20 English-taught degree programme(s)" in docs[0]["content"]
    assert "Business Information Technology" in docs[0]["content"]
    assert docs[0]["source_url"] == "https://www.haaga-helia.fi/en"


def test_programme_search_uses_catalogue_profiles(scoped_conn):
    docs = rag.retrieve_chunks(scoped_conn, "Which universities offer English-taught master's programmes in business?")
    assert len(docs) >= 4
    assert all(doc["doc_type"] == "university" for doc in docs)
    assert any("business" in doc["content"].lower() for doc in docs)
    assert all("English-taught degree programme" in doc["content"] for doc in docs)


@pytest.mark.parametrize(
    ("question", "expected_topic_fragment", "expected_source_fragment"),
    [
        ("What courses are in the Software Development major at ITBBA?", "ITBBA Software Development major", "opinto-opas.haaga-helia.fi/131320"),
        ("What is Back End Programming at ITBBA?", "Back End Programming - ITBBA course SOF003AS3AE", "/course/SOF003AS3AE"),
    ],
)
def test_itbba_course_questions_use_verified_peppi_mapping(scoped_conn, question, expected_topic_fragment, expected_source_fragment):
    docs = rag.retrieve_chunks(scoped_conn, question)
    assert docs
    assert docs[0]["doc_type"] in {"itbba_major", "itbba_course"}
    assert expected_topic_fragment in docs[0]["topic"]
    assert expected_source_fragment in docs[0]["source_url"]
    assert "planning" in docs[0]["content"].lower() or "published" in docs[0]["content"].lower()


def test_everyday_life_retrieval_stays_focused(scoped_conn):
    funds = rag.retrieve_chunks(scoped_conn, "How much money do I need for a student residence permit?")
    assert [doc["topic"] for doc in funds] == ["migri_funds"]
    yths = rag.retrieve_chunks(scoped_conn, "How much is the YTHS healthcare fee in 2027?")
    assert [doc["topic"] for doc in yths] == ["yths_fshs_fee"]


def test_catalogue_change_invalidates_generated_answer_cache(tmp_path):
    path = tmp_path / "cache-fingerprint.db"
    seed(db_path=path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        before = rag._cache_namespace(conn)
        conn.execute("UPDATE programmes SET title = title || ' updated' WHERE id = 1")
        conn.commit()
        after = rag._cache_namespace(conn)
        assert before != after
    finally:
        conn.close()


def test_business_university_answer_is_exhaustive_and_deterministic(scoped_conn):
    result = rag.answer_question(scoped_conn, "Which universities offer business programmes?")
    assert result["model"] == "catalogue-search"
    assert result["cached"] is False
    answer = result["answer"]
    assert "34 institutions offer" in answer
    assert "277 matching programme(s)" in answer
    assert "Research universities (13):" in answer
    assert "Universities of applied sciences (21):" in answer
    # These were absent from the earlier top-six sample; they must now appear.
    for institution in ["University of Vaasa", "Turku University of Applied Sciences", "LAB University of Applied Sciences"]:
        assert institution in answer
    assert "not a ranked or selected sample" in answer
    assert result["citations"][0]["topic"] == "Studyinfo - official degree catalogue snapshot"
    assert result["citations"][0]["last_verified"] == "2026-12-26"


def test_master_level_ranking_filters_every_catalogue_record(scoped_conn):
    result = rag.answer_question(scoped_conn, "Which universities offer English-taught master's programmes in business?")
    assert result["model"] == "catalogue-search"
    assert "32 institutions offer" in result["answer"]
    assert "master's-level degree programme" in result["answer"]
    assert "164 matching programme(s)" in result["answer"]
    assert "Universities of applied sciences (19):" in result["answer"]


def test_uas_ranking_lists_only_all_matching_uas(scoped_conn):
    result = rag.answer_question(scoped_conn, "Which UAS offer engineering?")
    assert result["model"] == "catalogue-search"
    assert "19 institutions offer" in result["answer"]
    assert "157 matching programme(s)" in result["answer"]
    assert "Research universities" not in result["answer"]
    assert "for UAS institutions" in result["answer"]
    assert "Metropolia University of Applied Sciences" in result["answer"]


def test_general_university_or_everyday_question_is_not_misrouted(scoped_conn):
    assert rag._catalogue_ranking_answer(scoped_conn, "Which universities are in Finland?") is None
    assert rag._catalogue_ranking_answer(scoped_conn, "How much money do I need for a student residence permit?") is None
