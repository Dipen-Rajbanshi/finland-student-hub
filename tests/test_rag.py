import hashlib
import io
import json
import urllib.error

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
    focused = rag.retrieve_chunks(kb_conn, FUNDS_QUESTION, limit=2)
    assert [c["topic"] for c in focused] == ["migri_funds"]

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
    assert "couldn't reach the AI model just now" in first["answer"]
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


def test_ai_gateway_request_is_openai_compatible_and_uses_bearer_credential(monkeypatch):
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": "  Grounded answer [1]  "}}]}).encode()
        )

    monkeypatch.setattr(rag.urllib.request, "urlopen", fake_urlopen)
    chunks = [
        {
            "topic": "migri_funds",
            "content": "Non-EU/EEA students need EUR 9,600 for a residence permit.",
            "source_url": MIGRI_URL,
            "last_verified": "2026-12-25",
        }
    ]

    answer = rag._call_ai_gateway(FUNDS_QUESTION, "non_eu", chunks, "oidc-token-123")

    assert answer == "Grounded answer [1]"
    assert captured["url"] == rag.AI_GATEWAY_URL + "/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer oidc-token-123"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["timeout"] == rag.AI_GATEWAY_TIMEOUT
    payload = captured["payload"]
    assert payload["model"] == rag.AI_GATEWAY_MODEL
    assert payload["stream"] is False
    assert payload["max_completion_tokens"] == rag.AI_GATEWAY_MAX_TOKENS
    assert payload["reasoning"] == {"effort": rag.AI_GATEWAY_REASONING_EFFORT}
    assert payload["messages"][0]["role"] == "system"
    system_prompt = payload["messages"][0]["content"]
    assert "Student Buddy" in system_prompt
    assert "Answer ONLY using the numbered CONTEXT chunks provided with the question." in system_prompt
    assert "Do not include raw URLs, markdown links or a references list" in system_prompt
    assert "Preserve the context's qualifications" in system_prompt
    prompt = payload["messages"][1]["content"]
    assert FUNDS_QUESTION in prompt
    assert "EUR 9,600" in prompt
    assert MIGRI_URL in prompt
    assert "verified" in prompt.lower()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (json.dumps({"choices": [{"message": {"content": [{"type": "text", "text": "Hello student"}]}}]}).encode(), "Hello student"),
        (json.dumps({"choices": []}).encode(), None),
        (json.dumps({"choices": [{}]}).encode(), None),
        (json.dumps({"choices": [{"message": {"content": "   "}}]}).encode(), None),
        (json.dumps({"choices": [{"message": {"content": None}}]}).encode(), None),
        (b"not json", None),
    ],
)
def test_ai_gateway_handles_valid_and_malformed_responses(monkeypatch, body, expected):
    monkeypatch.setattr(rag.urllib.request, "urlopen", lambda req, timeout: _FakeResponse(body))
    assert rag._call_ai_gateway("Question?", "eu", [], "credential") == expected


def test_ai_gateway_errors_return_none_without_exposing_credentials(monkeypatch, caplog):
    def unauthorized(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(rag.urllib.request, "urlopen", unauthorized)
    result = rag._call_ai_gateway("Question?", "non_eu", [], "super-secret-token")
    assert result is None
    assert "super-secret-token" not in caplog.text
    assert "HTTP 401" in caplog.text


def test_ai_gateway_logs_sanitized_provider_error_type_and_message(monkeypatch, caplog):
    body = json.dumps({"error": {"type": "customer_verification_required", "message": "Add a payment method to continue."}}).encode()

    def forbidden(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(body))

    monkeypatch.setattr(rag.urllib.request, "urlopen", forbidden)
    assert rag._call_ai_gateway("Question?", "non_eu", [], "secret-token") is None
    assert "HTTP 403" in caplog.text
    assert "customer_verification_required" in caplog.text
    assert "Add a payment method to continue." in caplog.text
    assert "secret-token" not in caplog.text


def test_gateway_answer_is_generated_cached_and_not_sent_to_local_ollama(kb_conn, monkeypatch):
    gateway_calls = []

    def fake_gateway(question, residency, chunks, credential):
        gateway_calls.append((question, residency, credential, [c["topic"] for c in chunks]))
        return "Generated with the hosted model [1]."

    def local_must_not_run(*args):
        raise AssertionError("Local Ollama must not run when a gateway credential is present")

    monkeypatch.setattr(rag, "_call_ai_gateway", fake_gateway)
    monkeypatch.setattr(rag, "_call_ollama", local_must_not_run)

    first = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="per-request-oidc")
    assert first["model"] == rag.AI_GATEWAY_MODEL
    assert first["cached"] is False
    assert first["answer"] == "Generated with the hosted model [1]."
    assert first["citations"][0]["topic"] == "migri_funds"
    assert len(first["citations"]) == 1
    assert len(gateway_calls) == 1
    called_question, called_residency, called_credential, called_topics = gateway_calls[0]
    assert (called_question, called_residency, called_credential) == (FUNDS_QUESTION, "non_eu", "per-request-oidc")
    assert called_topics == ["migri_funds"]

    cached = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="rotated-oidc-token")
    assert cached["model"] == rag.AI_GATEWAY_MODEL
    assert cached["cached"] is True
    assert cached["answer"] == first["answer"]
    assert cached["citations"] == first["citations"]
    assert len(gateway_calls) == 1
    assert len(_cache_rows(kb_conn)) == 1


def test_gateway_failure_falls_back_honestly_and_is_not_cached(kb_conn, monkeypatch):
    monkeypatch.setattr(rag, "_call_ai_gateway", lambda *args: None)
    monkeypatch.setattr(rag, "_call_ollama", lambda *args: (_ for _ in ()).throw(AssertionError("local model disabled")))

    first = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="per-request-oidc")
    second = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="per-request-oidc")

    assert first["model"] == second["model"] == "fallback-kb"
    assert first["cached"] is second["cached"] is False
    assert "couldn't reach the AI model just now" in first["answer"]
    assert "EUR 9,600" in first["answer"]
    assert _cache_rows(kb_conn) == []


def test_cache_does_not_mix_local_and_hosted_model_answers(kb_conn, monkeypatch):
    monkeypatch.setattr(rag, "_call_ollama", lambda q, r, c: "Local answer")
    monkeypatch.setattr(rag, "_call_ai_gateway", lambda q, r, c, credential: "Hosted generated answer")

    local = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    hosted = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="oidc")

    assert local["model"] == rag.OLLAMA_MODEL and local["cached"] is False
    assert hosted["model"] == rag.AI_GATEWAY_MODEL and hosted["cached"] is False
    assert hosted["answer"] == "Hosted generated answer"
    assert len(_cache_rows(kb_conn)) == 2
    assert rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")["answer"] == "Local answer"
    assert rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="oidc")["answer"] == "Hosted generated answer"


def test_gateway_credential_prefers_request_header_then_env(monkeypatch):
    monkeypatch.delenv("AI_GATEWAY_API_KEY", raising=False)
    monkeypatch.delenv("VERCEL_OIDC_TOKEN", raising=False)
    assert rag._gateway_credential() == ""
    assert rag.configured_ai_mode() == "ollama-if-available"

    monkeypatch.setenv("AI_GATEWAY_API_KEY", "api-key-env")
    assert rag._gateway_credential() == "api-key-env"
    assert rag._gateway_credential("request-oidc") == "request-oidc"
    assert rag.configured_ai_mode("request-oidc") == f"gateway:{rag.AI_GATEWAY_MODEL}"

    monkeypatch.setenv("FSH_DISABLE_REMOTE_AI", "1")
    assert rag.configured_ai_mode("request-oidc") == "ollama-if-available"
    assert rag._remote_ai_enabled("request-oidc") is False


def test_only_cited_sources_are_returned_and_markers_are_renumbered():
    citations = [
        {"topic": "migri_funds"},
        {"topic": "hoas_housing"},
        {"topic": "dvv_registration"},
        {"topic": "hsfee"},
    ]
    answer, selected = rag._citations_used_in_answer(
        "Registration steps come from [3]. Funds evidence comes from [1] and is repeated [3]. Unknown [99].",
        citations,
    )

    assert answer == "Registration steps come from [1]. Funds evidence comes from [2] and is repeated [1]. Unknown [99]."
    assert [c["topic"] for c in selected] == ["dvv_registration", "migri_funds"]


def test_generated_answer_without_citation_markers_does_not_claim_sources(kb_conn, monkeypatch):
    monkeypatch.setattr(rag, "_call_ollama", lambda q, r, c: "An uncited generated answer.")
    result = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert result["cached"] is False
    assert result["citations"] == []


def test_fallback_keeps_all_retrieved_notes_as_sources(kb_conn, monkeypatch):
    monkeypatch.setattr(rag, "_call_ollama", lambda q, r, c: None)
    result = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu")
    assert result["model"] == "fallback-kb"
    assert result["citations"][0]["topic"] == "migri_funds"
    assert [c["topic"] for c in result["citations"]] == ["migri_funds"]


def test_call_gemini_uses_google_ai_studio_native_request(monkeypatch):
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeResponse(json.dumps({
            "candidates": [{
                "content": {"parts": [
                    {"text": "hidden reasoning", "thought": True},
                    {"text": "Useful grounded answer [1]."},
                ]}
            }]
        }).encode())

    monkeypatch.setattr(rag.urllib.request, "urlopen", fake_urlopen)
    chunks = [{
        "topic": "migri_funds",
        "content": "Non-EU/EEA students need EUR 9,600.",
        "source_url": MIGRI_URL,
        "last_verified": "2026-12-25",
    }]
    answer = rag._call_gemini(FUNDS_QUESTION, "non_eu", chunks, "gemini-test-key")

    assert answer == "Useful grounded answer [1]."
    assert captured["url"] == f"{rag.GEMINI_API_BASE}/models/{rag.GEMINI_MODEL}:generateContent"
    assert captured["headers"]["x-goog-api-key"] == "gemini-test-key"
    assert captured["timeout"] == rag.GEMINI_TIMEOUT
    payload = captured["payload"]
    assert "Student Buddy" in payload["systemInstruction"]["parts"][0]["text"]
    prompt = payload["contents"][0]["parts"][0]["text"]
    assert FUNDS_QUESTION in prompt and MIGRI_URL in prompt
    config = payload["generationConfig"]
    assert config["maxOutputTokens"] == rag.GEMINI_MAX_OUTPUT_TOKENS
    assert config["thinkingConfig"] == {"thinkingLevel": rag.GEMINI_THINKING_LEVEL}


def test_call_gemini_rejects_empty_or_malformed_responses(monkeypatch, caplog):
    for body in [b"not json", json.dumps({"candidates": []}).encode(), json.dumps({"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}]}).encode()]:
        monkeypatch.setattr(rag.urllib.request, "urlopen", lambda req, timeout, body=body: _FakeResponse(body))
        assert rag._call_gemini("Question?", "non_eu", [], "secret") is None

    monkeypatch.setattr(rag.urllib.request, "urlopen", lambda req, timeout: (_ for _ in ()).throw(OSError("offline")))
    assert rag._call_gemini("Question?", "non_eu", [], "secret") is None
    assert "Gemini API request failed: OSError" in caplog.text
    assert "secret" not in caplog.text


def test_gemini_key_selects_provider_before_gateway_and_uses_model_scoped_cache(kb_conn, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    calls = []

    def fake_gemini(question, residency, chunks, key):
        calls.append((question, residency, key))
        return "Gemini grounded answer [1]."

    def gateway_must_not_run(*args):
        raise AssertionError("Gateway should not run when Gemini is configured")

    monkeypatch.setattr(rag, "_call_gemini", fake_gemini)
    monkeypatch.setattr(rag, "_call_ai_gateway", gateway_must_not_run)
    assert rag.configured_ai_mode("oidc-token") == f"gemini:{rag.GEMINI_MODEL}"

    first = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="oidc-token")
    assert first["model"] == rag.GEMINI_MODEL
    assert first["cached"] is False
    assert first["answer"] == "Gemini grounded answer [1]."
    assert [c["topic"] for c in first["citations"]] == ["migri_funds"]
    assert calls == [(FUNDS_QUESTION, "non_eu", "gemini-test-key")]

    second = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="oidc-token")
    assert second["cached"] is True and second["model"] == rag.GEMINI_MODEL
    assert len(calls) == 1


def test_gemini_outage_falls_back_to_gateway_credit_with_correct_model_cache(kb_conn, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.setattr(rag, "_call_gemini", lambda *args: None)
    monkeypatch.setattr(rag, "_call_ai_gateway", lambda *args: "Gateway backup answer [1].")

    first = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="oidc-token")
    assert first["model"] == rag.AI_GATEWAY_MODEL
    assert first["cached"] is False
    assert first["answer"] == "Gateway backup answer [1]."
    assert [c["topic"] for c in first["citations"]] == ["migri_funds"]

    second = rag.answer_question(kb_conn, FUNDS_QUESTION, "non_eu", gateway_token="oidc-token")
    assert second["model"] == rag.AI_GATEWAY_MODEL
    assert second["cached"] is True
