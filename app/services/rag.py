import hashlib
import http.client
import json
import os
import re
import sqlite3
import urllib.request
from typing import Any

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "45"))

# Bump this whenever the cache-key format changes so older rows stop matching.
CACHE_SCHEMA_VERSION = "v2"

SYSTEM_PROMPT = """You are the Finland Student Hub assistant.
Answer ONLY using the provided CONTEXT chunks.
Rules:
1. If the context does not contain the answer, say you cannot confirm it and point to the official source URLs in context.
2. Include exact source URLs and note the 'last_verified' date for any figures or deadlines.
3. Keep answers concise, practical, and easy for students to scan.
"""


def _normalize_question(question: str, residency: str, namespace: str) -> str:
    cleaned = re.sub(r"\s+", " ", question.strip().lower())
    return f"{CACHE_SCHEMA_VERSION}|{residency}|{OLLAMA_MODEL}|{namespace}|{cleaned}"


def _question_hash(question: str, residency: str, namespace: str) -> str:
    key = _normalize_question(question, residency, namespace).encode("utf-8")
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


def _call_ollama(question: str, residency: str, chunks: list[dict[str, Any]]) -> str | None:
    if os.getenv("FSH_DISABLE_OLLAMA", "").strip().lower() in {"1", "true", "yes"}:
        return None
    if not OLLAMA_URL.strip():
        return None
    context_text = "\n\n".join(
        f"[{i+1}] Topic: {c['topic']} | Verified: {c['last_verified']} | Source: {c['source_url']}\n{c['content']}"
        for i, c in enumerate(chunks)
    )
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "options": {"temperature": 0.2},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Student residency filter: {residency}\nQuestion: {question}\n\nCONTEXT:\n{context_text}",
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


def answer_question(conn: sqlite3.Connection, question: str, residency: str = "non_eu") -> dict[str, Any]:
    namespace = _cache_namespace(conn)
    q_hash = _question_hash(question, residency, namespace)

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
            "model": OLLAMA_MODEL,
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

    llm_answer = _call_ollama(question, residency, chunks)
    if llm_answer:
        answer = llm_answer
        engine = OLLAMA_MODEL
        # Only genuine model answers are cached. Fallback output is cheap to
        # rebuild and would otherwise pin the assistant to degraded replies.
        conn.execute(
            """
            INSERT OR REPLACE INTO chat_cache (question_hash, question, answer, citations_json)
            VALUES (?, ?, ?, ?)
            """,
            (q_hash, question, answer, json.dumps(citations)),
        )
        conn.commit()
    else:
        bullets = "\n".join(
            f"- {c['content']} (Source: {c['source_url']}, verified {c['last_verified']})"
            for c in chunks
        )
        answer = (
            "Local Ollama wasn't reachable, so here are the closest verified notes from your knowledge base:\n"
            + bullets
        )
        engine = "fallback-kb"

    return {
        "question": question,
        "answer": answer,
        "citations": citations,
        "cached": False,
        "model": engine,
    }
