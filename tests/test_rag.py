import hashlib
import json

import pytest

from app.services import rag

FUNDS_QUESTION = "How much money do I need for a Migri student permit?"
MIGRI_URL = "https://migri.fi/en/information-for-students"


def _cache_rows(conn):
    return conn.execute("SELECT question_hash, question, answer FROM chat_cache").fetchall()


def test_retrieval_ranks_the_most_relevant_note_first(kb_conn):
    chunks = rag.retrieve_chunks(kb_conn, FUNDS_QUESTION)

    assert chunks[0]["topic"] == "migri_funds"
    assert chunks[0]["source_url"] == MIGRI_URL
    assert "EUR 9,600" in chunks[0]["content"]


def test_retrieval_respects_limit_and_falls_back_to_first_notes(kb_conn):
    assert len(rag.retrieve_chunks(kb_conn, FUNDS_QUESTION, limit=2)) == 2

    # A question with no overlapping keywords still gets a couple of notes.
    chunks = rag.retrieve_chunks(kb_conn, "zzzz qqqq")
    assert [c["topic"] for c in chunks] == ["migri_funds", "yths_fshs_fee"]


def test_retrieval_returns_empty_when_knowledge_base_is_empty(kb_conn):
    kb_conn.execute("DELETE FROM kb_chunks")
    assert rag.retrieve_chunks(kb_conn, FUNDS_QUESTION) == []


def test_fallback_answer_is_returned_but_never_cached(kb_conn, monkeypatch):
    calls = []

    def unavailable(question, residency, chunks):
        calls.append(question)
        return None

    monkeypatch.setattr(rag, "_call_ollama", unavailable)

    first = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    second = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")

    assert first["model"] == "fallback-kb"
    assert first["cached"] is False
    assert second["model"] == "fallback-kb"
    assert second["cached"] is False
    assert len(calls) == 2, "fallback must be recomputed so a recovering model is picked up"
    assert _cache_rows(kb_conn) == []
    assert "Local Ollama wasn't reachable" in first["answer"]
    assert MIGRI_URL in first["answer"]
    assert first["citations"][0]["topic"] == "migri_funds"
    assert first["citations"][0]["source_url"] == MIGRI_URL
    assert first["citations"][0]["last_verified"] == "2026-12-25"


def test_fallback_recovers_as_soon_as_model_becomes_available(kb_conn, monkeypatch):
    state = {"available": False}

    def maybe_model(question, residency, chunks):
        return "Live model answer [1]" if state["available"] else None

    monkeypatch.setattr(rag, "_call_ollama", maybe_model)

    degraded = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert degraded["model"] == "fallback-kb"
    assert _cache_rows(kb_conn) == []

    state["available"] = True
    live = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert live["model"] == rag.OLLAMA_MODEL
    assert live["cached"] is False
    assert live["answer"] == "Live model answer [1]"
    assert len(_cache_rows(kb_conn)) == 1

    cached = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert cached["cached"] is True
    assert cached["answer"] == "Live model answer [1]"


def test_model_answer_is_cached_and_reused_for_normalised_question(kb_conn, monkeypatch):
    calls = []

    def fake_model(question, residency, chunks):
        calls.append((question, residency, [c["topic"] for c in chunks]))
        return "Grounded answer [1]"

    monkeypatch.setattr(rag, "_call_ollama", fake_model)

    first = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    second = rag.answer_question(kb_conn, "  " + FUNDS_QUESTION.upper() + "  ", "non_eu")

    assert first["cached"] is False
    assert first["model"] == rag.OLLAMA_MODEL
    assert first["answer"] == "Grounded answer [1]"
    assert first["citations"][0]["topic"] == "migri_funds"

    assert second["cached"] is True
    assert second["answer"] == first["answer"]
    assert second["citations"] == first["citations"]
    assert second["model"] == rag.OLLAMA_MODEL
    assert len(calls) == 1, "same normalised question must not call the model twice"

    rows = _cache_rows(kb_conn)
    assert len(rows) == 1
    assert rows[0]["question"] == FUNDS_QUESTION


def test_editing_a_knowledge_base_note_invalidates_cached_answer(kb_conn, monkeypatch):
    replies = iter(["Answer from old notes", "Answer from updated notes"])
    calls = []

    def fake_model(question, residency, chunks):
        calls.append(chunks)
        return next(replies)

    monkeypatch.setattr(rag, "_call_ollama", fake_model)

    first = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert first["answer"] == "Answer from old notes"
    assert rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")["cached"] is True
    assert len(calls) == 1

    kb_conn.execute(
        "UPDATE kb_chunks SET content = ? WHERE topic = 'migri_funds'",
        ("Updated funds guidance.",),
    )
    kb_conn.commit()

    refreshed = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert refreshed["cached"] is False
    assert refreshed["answer"] == "Answer from updated notes"
    assert len(calls) == 2
    assert any(c["content"] == "Updated funds guidance." for c in calls[1])

    # The superseded row may remain, but only the new answer is reachable.
    assert len(_cache_rows(kb_conn)) == 2
    again = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert again["cached"] is True
    assert again["answer"] == "Answer from updated notes"
    assert len(calls) == 2


def test_adding_and_removing_a_note_each_invalidate_cache(kb_conn, monkeypatch):
    calls = []

    def fake_model(question, residency, chunks):
        calls.append(len(chunks))
        return f"model call {len(calls)}"

    monkeypatch.setattr(rag, "_call_ollama", fake_model)

    rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")["cached"] is True

    kb_conn.execute(
        "INSERT INTO kb_chunks (topic, content, source_url, last_verified) VALUES (?, ?, ?, ?)",
        ("kela_support", "Kela info.", "https://www.kela.fi/", "2026-12-25"),
    )
    kb_conn.commit()
    added = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert added["cached"] is False
    assert added["answer"] == "model call 2"
    assert len(calls) == 2

    kb_conn.execute("DELETE FROM kb_chunks WHERE topic = 'yths_fshs_fee'")
    kb_conn.commit()
    removed = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert removed["cached"] is False
    assert removed["answer"] == "model call 3"
    assert len(calls) == 3


def test_returning_to_an_earlier_knowledge_state_can_reuse_its_answer(kb_conn, monkeypatch):
    """Cache keys are content-addressed: reverting an edit makes the old answer valid again."""
    calls = []

    def fake_model(question, residency, chunks):
        calls.append(question)
        return f"model call {len(calls)}"

    monkeypatch.setattr(rag, "_call_ollama", fake_model)

    original = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert original["answer"] == "model call 1"

    kb_conn.execute("UPDATE kb_chunks SET content = 'Temporarily different.' WHERE topic = 'migri_funds'")
    kb_conn.commit()
    edited = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert edited["cached"] is False
    assert edited["answer"] == "model call 2"

    kb_conn.execute(
        "UPDATE kb_chunks SET content = ? WHERE topic = 'migri_funds'",
        (
            "Non-EU/EEA students applying for a Finnish residence permit generally need "
            "EUR 9,600 in their own bank account for studies of 1 year or longer, plus "
            "tuition fees if unpaid.",
        ),
    )
    kb_conn.commit()
    reverted = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert reverted["cached"] is True
    assert reverted["answer"] == original["answer"]
    assert len(calls) == 2


def test_changing_the_system_prompt_invalidates_cache(kb_conn, monkeypatch):
    calls = []

    def fake_model(question, residency, chunks):
        calls.append(question)
        return f"reply {len(calls)}"

    monkeypatch.setattr(rag, "_call_ollama", fake_model)

    rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")["cached"] is True

    monkeypatch.setattr(rag, "SYSTEM_PROMPT", rag.SYSTEM_PROMPT + "\n4. Reply in bullet points.\n")
    refreshed = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")

    assert refreshed["cached"] is False
    assert refreshed["answer"] == "reply 2"
    assert len(calls) == 2


def test_cache_is_scoped_by_residency_and_model(kb_conn, monkeypatch):
    calls = []

    def fake_model(question, residency, chunks):
        calls.append((residency, rag.OLLAMA_MODEL))
        return f"{rag.OLLAMA_MODEL} answering for {residency}"

    monkeypatch.setattr(rag, "_call_ollama", fake_model)

    non_eu = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert non_eu["cached"] is False
    assert rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")["cached"] is True

    eu = rag.answer_question(kb_conn, FUNDS_QUESTION, "eu")
    assert eu["cached"] is False
    assert eu["answer"] == f"{rag.OLLAMA_MODEL} answering for eu"

    monkeypatch.setattr(rag, "OLLAMA_MODEL", "other-model:test")
    other = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert other["cached"] is False
    assert other["model"] == "other-model:test"
    assert other["answer"] == "other-model:test answering for non_eu"

    assert len(calls) == 3
    assert len(_cache_rows(kb_conn)) == 3


def test_legacy_fallback_cache_rows_are_not_served(kb_conn, monkeypatch):
    # Reproduce the pre-fix key and a degraded answer already stuck in data/app.db.
    legacy_key = hashlib.sha256(
        f"non_eu|{rag.OLLAMA_MODEL}|{FUNDS_QUESTION.strip().lower()}".encode("utf-8")
    ).hexdigest()
    kb_conn.execute(
        "INSERT INTO chat_cache (question_hash, question, answer, citations_json) VALUES (?, ?, ?, ?)",
        (legacy_key, FUNDS_QUESTION, "Local Ollama wasn't reachable, so here are...", json.dumps([])),
    )
    kb_conn.commit()

    monkeypatch.setattr(rag, "_call_ollama", lambda q, r, c: "Fresh live answer")
    result = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")

    assert result["cached"] is False
    assert result["answer"] == "Fresh live answer"
    assert result["model"] == rag.OLLAMA_MODEL


def test_cache_namespace_depends_on_knowledge_base(kb_conn):
    before = rag._cache_namespace(kb_conn)
    assert len(before) == 64
    assert rag._cache_namespace(kb_conn) == before

    kb_conn.execute("UPDATE kb_chunks SET last_verified = '2027-01-15' WHERE topic = 'hoas_housing'")
    kb_conn.commit()
    assert rag._cache_namespace(kb_conn) != before


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return self._body


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (json.dumps({"message": {"content": "  Hello student  "}}).encode(), "Hello student"),
        (json.dumps({"message": {"content": "   "}}).encode(), None),
        (json.dumps({"message": {}}).encode(), None),
        (json.dumps({"done": True}).encode(), None),
        (json.dumps(["unexpected"]).encode(), None),
        (b"not json", None),
        (b"\xff\xfe", None),
    ],
)
def test_call_ollama_handles_valid_and_malformed_responses(monkeypatch, body, expected):
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["timeout"] = timeout
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        return _FakeResponse(body)

    monkeypatch.setattr(rag.urllib.request, "urlopen", fake_urlopen)
    chunks = [{"topic": "t", "content": "c", "source_url": "https://example.test", "last_verified": "2026-12-25"}]

    assert rag._call_ollama("Question?", "eu", chunks) == expected
    assert captured["payload"]["model"] == rag.OLLAMA_MODEL
    assert captured["payload"]["stream"] is False
    assert "Question?" in captured["payload"]["messages"][1]["content"]
    assert "Source: https://example.test" in captured["payload"]["messages"][1]["content"]


@pytest.mark.parametrize("error", [OSError("connection refused"), TimeoutError("timed out"), ValueError("bad")])
def test_call_ollama_returns_none_on_transport_errors(monkeypatch, error):
    def failing_urlopen(req, timeout):
        raise error

    monkeypatch.setattr(rag.urllib.request, "urlopen", failing_urlopen)
    assert rag._call_ollama("Question?", "non_eu", []) is None


def test_hosted_mode_can_disable_ollama_and_uses_grounded_fallback(kb_conn, monkeypatch):
    monkeypatch.setenv("FSH_DISABLE_OLLAMA", "1")

    def should_not_be_called(*args, **kwargs):
        raise AssertionError("Ollama must not be contacted when disabled")

    monkeypatch.setattr(rag.urllib.request, "urlopen", should_not_be_called)
    result = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert result["model"] == "fallback-kb"
    assert result["cached"] is False
    assert "EUR 9,600" in result["answer"]
    assert _cache_rows(kb_conn) == []
