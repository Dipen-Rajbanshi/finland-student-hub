import hashlib
import http.client
import json
import logging
import os
import re
import sqlite3
import urllib.error
import urllib.request
from typing import Any

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "45"))
AI_GATEWAY_URL = os.getenv("AI_GATEWAY_URL", "https://ai-gateway.vercel.sh/v1").rstrip("/")
AI_GATEWAY_MODEL = os.getenv("AI_GATEWAY_MODEL", "openai/gpt-5-nano")
AI_GATEWAY_TIMEOUT = float(os.getenv("AI_GATEWAY_TIMEOUT", "90"))
AI_GATEWAY_MAX_TOKENS = int(os.getenv("AI_GATEWAY_MAX_TOKENS", "1500"))
AI_GATEWAY_REASONING_EFFORT = os.getenv("AI_GATEWAY_REASONING_EFFORT", "minimal").strip().lower()

# Bump this whenever the cache-key format changes so older rows stop matching.
CACHE_SCHEMA_VERSION = "v3"
logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are Student Buddy for Finland Student Hub.
Answer ONLY using the numbered CONTEXT chunks provided with the question.

HOW TO ANSWER
1. If CONTEXT contains the relevant facts, answer the question directly. Do not say you cannot confirm when the needed facts are present.
2. Cover only what the student asked. Ignore unrelated chunks. Never add a fact, office name, step, recommendation or website that is not explicitly supported by CONTEXT.
3. Cite every factual sentence with the number of the context chunk you used, like [1]. Use only numbers you actually rely on. Never invent a source number.
4. Do not include raw URLs, markdown links or a references list in your answer. The interface shows a linked source list for your citations automatically.
5. Preserve the context's qualifications: generally, usually, typically, can and may. Do not turn a typical practice into an absolute requirement.
6. If only part of the question is covered, answer that part and briefly say what the verified notes do not establish.
7. Be concise, practical and easy to scan. Use plain English and short paragraphs or bullets.
8. Never ask for or repeat passport numbers, personal identity codes, bank details, health information or other sensitive identifiers.
"""


def _normalize_question(question: str, residency: str, namespace: str, model: str | None = None) -> str:
    cleaned = re.sub(r"\s+", " ", question.strip().lower())
    selected_model = model or OLLAMA_MODEL
    return f"{CACHE_SCHEMA_VERSION}|{residency}|{selected_model}|{namespace}|{cleaned}"


def _question_hash(question: str, residency: str, namespace: str, model: str | None = None) -> str:
    key = _normalize_question(question, residency, namespace, model).encode("utf-8")
    return hashlib.sha256(key).hexdigest()


def _knowledge_fingerprint(conn: sqlite3.Connection) -> str:
    """Hash the current knowledge-base rows so edited notes invalidate cached answers."""
    rows = conn.execute(
        "SELECT id, topic, content, source_url, last_verified FROM kb_chunks ORDER BY id"
    ).fetchall()
    digest = hashlib.sha256()
    for row in rows:
        record = json.dumps(list(row), ensure_ascii=False, separators=(",", ":"))
        digest.update(record.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _cache_namespace(conn: sqlite3.Connection) -> str:
    """Combined fingerprint of the cache format, system prompt and knowledge base."""
    digest = hashlib.sha256()
    digest.update(CACHE_SCHEMA_VERSION.encode("utf-8"))
    digest.update(b"\0")
    digest.update(SYSTEM_PROMPT.encode("utf-8"))
    digest.update(b"\0")
    digest.update(_knowledge_fingerprint(conn).encode("ascii"))
    return digest.hexdigest()


def retrieve_chunks(conn: sqlite3.Connection, question: str, limit: int = 4) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, topic, content, source_url, last_verified FROM kb_chunks"
    ).fetchall()
    if not rows:
        return []

    tokens = set(re.findall(r"[a-z0-9]{3,}", question.lower()))
    scored: list[tuple[int, dict[str, Any]]] = []

    for r in rows:
        row = dict(r)
        haystack = f"{row['topic']} {row['content']}".lower()
        score = sum(1 for t in tokens if t in haystack)
        scored.append((score, row))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    matched = [row for score, row in scored[:limit] if score > 0]
    return matched if matched else [row for _, row in scored[: min(2, len(scored))]]


def _context_text(chunks: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        f"[{i+1}] Topic: {c['topic']} | Verified: {c['last_verified']} | Source: {c['source_url']}\n{c['content']}"
        for i, c in enumerate(chunks)
    )


def _user_prompt(question: str, residency: str, chunks: list[dict[str, Any]]) -> str:
    return f"Student residency filter: {residency}\nQuestion: {question}\n\nCONTEXT:\n{_context_text(chunks)}"


def _gateway_credential(explicit_token: str | None = None) -> str:
    return (explicit_token or os.getenv("AI_GATEWAY_API_KEY") or os.getenv("VERCEL_OIDC_TOKEN") or "").strip()


def _remote_ai_enabled(token: str | None = None) -> bool:
    disabled = os.getenv("FSH_DISABLE_REMOTE_AI", "").strip().lower() in {"1", "true", "yes"}
    return bool(_gateway_credential(token)) and not disabled


def configured_ai_mode(oidc_token: str | None = None) -> str:
    """Describe which answer engine the current deployment/request is configured to use."""
    if _remote_ai_enabled(oidc_token):
        return f"gateway:{AI_GATEWAY_MODEL}"
    if os.getenv("FSH_DISABLE_OLLAMA", "").strip().lower() in {"1", "true", "yes"}:
        return "grounded-fallback"
    return "ollama-if-available"


def _call_ai_gateway(
    question: str,
    residency: str,
    chunks: list[dict[str, Any]],
    credential: str,
) -> str | None:
    """Generate a grounded answer through Vercel AI Gateway's OpenAI-compatible API."""
    token = credential.strip()
    if not token or not AI_GATEWAY_URL.strip():
        return None
    payload = {
        "model": AI_GATEWAY_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _user_prompt(question, residency, chunks)},
        ],
        "max_completion_tokens": AI_GATEWAY_MAX_TOKENS,
        "stream": False,
    }
    if AI_GATEWAY_REASONING_EFFORT:
        payload["reasoning"] = {"effort": AI_GATEWAY_REASONING_EFFORT}
    req = urllib.request.Request(
        f"{AI_GATEWAY_URL}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "FinlandStudentHub/0.4",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=AI_GATEWAY_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return None
        message = choices[0].get("message")
        if not isinstance(message, dict):
            return None
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
        return content.strip() if isinstance(content, str) and content.strip() else None
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            raw = exc.read(2048).decode("utf-8", "replace")
            parsed = json.loads(raw)
            error = parsed.get("error", parsed) if isinstance(parsed, dict) else {}
            if isinstance(error, dict):
                detail = f" type={str(error.get('type', ''))[:80]} message={str(error.get('message', ''))[:240]}"
        except Exception:
            pass
        logger.warning("AI Gateway returned HTTP %s%s", exc.code, detail)
        return None
    except (OSError, TimeoutError, ValueError, http.client.HTTPException) as exc:
        logger.warning("AI Gateway request failed: %s", type(exc).__name__)
        return None


def _call_ollama(question: str, residency: str, chunks: list[dict[str, Any]]) -> str | None:
    if os.getenv("FSH_DISABLE_OLLAMA", "").strip().lower() in {"1", "true", "yes"}:
        return None
    if not OLLAMA_URL.strip():
        return None
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "options": {"temperature": 0.2},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _user_prompt(question, residency, chunks),
            },
        ],
    }

    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=OLLAMA_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            message = data.get("message") if isinstance(data, dict) else None
            if not isinstance(message, dict):
                return None
            content = message.get("content")
            return content.strip() if isinstance(content, str) and content.strip() else None
    except (OSError, TimeoutError, ValueError, http.client.HTTPException):
        return None


_CITATION_MARKER = re.compile(r"\[(\d+)\]")


def _citations_used_in_answer(answer: str, citations: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Keep only sources the generated answer numbered, renumbered to match the UI list."""
    ordered: list[int] = []
    for match in _CITATION_MARKER.finditer(answer):
        number = int(match.group(1))
        if 1 <= number <= len(citations) and number not in ordered:
            ordered.append(number)
    if not ordered:
        return answer, []
    mapping = {old: new for new, old in enumerate(ordered, start=1)}

    def replace(match: re.Match[str]) -> str:
        number = int(match.group(1))
        return f"[{mapping[number]}]" if number in mapping else match.group(0)

    return _CITATION_MARKER.sub(replace, answer), [citations[number - 1] for number in ordered]


def answer_question(
    conn: sqlite3.Connection,
    question: str,
    residency: str = "non_eu",
    gateway_token: str | None = None,
) -> dict[str, Any]:
    namespace = _cache_namespace(conn)
    credential = _gateway_credential(gateway_token)
    use_gateway = _remote_ai_enabled(gateway_token)
    active_model = AI_GATEWAY_MODEL if use_gateway else OLLAMA_MODEL
    q_hash = _question_hash(question, residency, namespace, active_model)

    cached = conn.execute(
        "SELECT question, answer, citations_json, created_at FROM chat_cache WHERE question_hash = ?",
        (q_hash,),
    ).fetchone()
    if cached:
        return {
            "question": cached["question"],
            "answer": cached["answer"],
            "citations": json.loads(cached["citations_json"]),
            "cached": True,
            "model": active_model,
        }

    chunks = retrieve_chunks(conn, question)
    citations = [
        {
            "topic": c["topic"],
            "source_url": c["source_url"],
            "last_verified": c["last_verified"],
        }
        for c in chunks
    ]

    if use_gateway:
        llm_answer = _call_ai_gateway(question, residency, chunks, credential)
        engine = AI_GATEWAY_MODEL
    else:
        llm_answer = _call_ollama(question, residency, chunks)
        engine = OLLAMA_MODEL
    if llm_answer:
        answer, used_citations = _citations_used_in_answer(llm_answer, citations)
        # Only genuine model answers are cached. Fallback output is cheap to
        # rebuild and would otherwise pin the assistant to degraded replies.
        conn.execute(
            """
            INSERT OR REPLACE INTO chat_cache (question_hash, question, answer, citations_json)
            VALUES (?, ?, ?, ?)
            """,
            (q_hash, question, answer, json.dumps(used_citations)),
        )
        conn.commit()
    else:
        if chunks:
            bullets = "\n".join(
                f"- {c['content']} (Source: {c['source_url']}, verified {c['last_verified']})"
                for c in chunks
            )
            answer = (
                "I couldn't reach the AI model just now, so here are the closest verified notes from the knowledge base:\n"
                + bullets
            )
        else:
            answer = (
                "I couldn't reach the AI model just now, and there is no matching verified note in the knowledge base. "
                "Please check Studyinfo or the relevant official authority website."
            )
        engine = "fallback-kb"
        used_citations = citations

    return {
        "question": question,
        "answer": answer,
        "citations": used_citations,
        "cached": False,
        "model": engine,
    }
