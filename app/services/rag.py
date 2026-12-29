import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import urllib.error
import urllib.request
from collections import Counter
from typing import Any

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "45"))
AI_GATEWAY_URL = os.getenv("AI_GATEWAY_URL", "https://ai-gateway.vercel.sh/v1").rstrip("/")
AI_GATEWAY_MODEL = os.getenv("AI_GATEWAY_MODEL", "openai/gpt-5-nano")
AI_GATEWAY_TIMEOUT = float(os.getenv("AI_GATEWAY_TIMEOUT", "90"))
AI_GATEWAY_MAX_TOKENS = int(os.getenv("AI_GATEWAY_MAX_TOKENS", "1500"))
AI_GATEWAY_REASONING_EFFORT = os.getenv("AI_GATEWAY_REASONING_EFFORT", "minimal").strip().lower()
GEMINI_API_BASE = os.getenv("GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_TIMEOUT = float(os.getenv("GEMINI_TIMEOUT", "45"))
GEMINI_MAX_OUTPUT_TOKENS = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "1500"))
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "minimal").strip().lower()
AI_PROVIDER = os.getenv("AI_PROVIDER", "auto").strip().lower()
CATALOGUE_META_PATH = Path(__file__).resolve().parents[2] / "data" / "catalogue_meta.json"

# Bump this whenever the cache-key format changes so older rows stop matching.
CACHE_SCHEMA_VERSION = "v4"
logger = logging.getLogger(__name__)
HAAGA_PILOT_PATH = Path(__file__).resolve().parents[2] / "data" / "haaga_itbba_pilot.json"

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
9. If the question asks for a list and CONTEXT contains only some matching records, present them as examples from the verified snapshot, not as a complete national list.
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
    # Retrieved programme/university and ITBBA course context must also
    # invalidate old generated answers when those verified datasets change.
    try:
        catalogue_rows = conn.execute(
            """
            SELECT p.oid, p.title, p.degree_level, p.credits, p.duration_months,
                   p.description, p.source_url, p.last_verified,
                   u.name, u.short_name, u.institution_type, u.city, u.website_url
            FROM programmes p JOIN universities u ON u.id = p.university_id
            ORDER BY p.oid
            """
        ).fetchall()
        for row in catalogue_rows:
            digest.update(json.dumps(list(row), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            digest.update(b"\n")
    except sqlite3.OperationalError:
        digest.update(b"no-catalogue-tables")
    try:
        digest.update(HAAGA_PILOT_PATH.read_bytes())
    except OSError:
        digest.update(b"no-itbba-pilot-file")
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


_TOKEN_ALIASES = {
    "application": "apply", "applications": "apply", "applying": "apply", "applied": "apply",
    "businesses": "business", "studies": "study",
    "accept": "accept", "accepted": "accept", "accepting": "accept", "acceptance": "accept",
    "enrol": "enrol", "enroll": "enrol", "enrolled": "enrol", "enrolling": "enrol", "enrolment": "enrol", "enrollment": "enrol",
    "admission": "apply", "admissions": "apply",
    "universities": "university", "institutions": "university", "institution": "university",
    "colleges": "university", "college": "university", "schools": "university", "school": "university",
    "polytechnic": "university", "polytechnics": "university", "uas": "university",
    "courses": "course", "modules": "course", "module": "course", "subjects": "course", "subject": "course",
    "classes": "course", "class": "course", "programmes": "programme", "programs": "programme", "program": "programme",
    "degrees": "degree", "fees": "fee", "costs": "cost", "funds": "fund", "money": "fund",
    "finance": "fund", "permits": "permit", "visa": "visa",
    "accommodation": "housing", "apartments": "housing", "discounts": "discount", "tickets": "ticket",
    "buses": "transport", "bus": "transport", "trains": "transport", "train": "transport", "tram": "transport",
    "health": "healthcare", "fshs": "yths", "registration": "register", "registered": "register",
    "deadlines": "deadline", "dates": "date", "requirements": "requirement", "requirement": "requirement",
    "studies": "study", "students": "student", "applicants": "applicant", "scholarship": "scholarship",
}
_STOP_WORDS = {
    "about", "after", "all", "also", "an", "and", "any", "are", "as", "at", "be", "been", "being", "by",
    "can", "could", "do", "does", "for", "from", "get", "got", "have", "has", "had", "he", "her", "his",
    "how", "i", "if", "in", "into", "is", "it", "its", "know", "make", "many", "me", "more", "most", "much",
    "my", "need", "needs", "no", "not", "of", "on", "or", "our", "per",
    "please", "possible", "should", "so", "some", "tell", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "this", "those", "to", "us", "use", "using", "via", "want", "wants", "was",
    "we", "were", "what", "when", "where", "which", "who", "why", "will", "with", "would", "you", "your", "tell",
}
_CATALOGUE_SIGNALS = {
    "university", "programme", "degree", "course", "bachelor", "master", "tuition", "scholarship",
    "campus", "english", "business", "technology", "engineering", "science", "nursing", "education",
    "law", "economics", "management", "accounting", "tourism", "hospitality", "design", "computing",
    "data", "analytics", "architecture", "medicine", "arts", "psychology", "social",
}
_ITBBA_SIGNALS = {
    "course", "major", "itbba", "haaga", "helia", "curriculum", "module", "subject", "programming",
    "software", "cloud", "ict", "technology", "digital", "data", "analytics",
}


def _canonical_token(word: str) -> str:
    token = word.lower().replace("\u2019", "'")
    token = _TOKEN_ALIASES.get(token, token)
    if len(token) > 4 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        token = token[:-1]
    return token


def _token_counts(text: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    text = re.sub(r"\bapplied sciences\b", "", text, flags=re.IGNORECASE)
    for raw in re.findall(r"[a-zA-Z0-9]+", text.lower()):
        token = _canonical_token(raw)
        if len(token) >= 3 and token not in _STOP_WORDS:
            counts[token] += 1
    return counts


def _degree_level_label(level: str) -> str:
    return {"bachelor": "Bachelor's degree", "master": "Master's degree", "bachelor_master": "Combined Bachelor's and Master's degree"}.get(level, level or "degree")


def _catalogue_documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Build compact retrieval documents from the verified official catalogue."""
    try:
        rows = conn.execute(
            """
            SELECT p.title, p.degree_level, p.credits, p.duration_months, p.description,
                   p.source_url, p.last_verified, u.name AS university_name, u.short_name,
                   u.institution_type, u.city, u.website_url, u.last_verified AS university_verified
            FROM programmes p JOIN universities u ON u.id = p.university_id
            ORDER BY u.name COLLATE NOCASE, p.title COLLATE NOCASE
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    if not rows:
        return []
    docs: list[dict[str, Any]] = []
    by_university: dict[str, list[Any]] = {}
    for row in rows:
        item = dict(row)
        by_university.setdefault(item["university_name"], []).append(item)
        kind = "UAS" if item["institution_type"] == "uas" else "research university"
        duration = f"{item['duration_months']} months" if item.get("duration_months") else "duration varies"
        description = re.sub(r"\s+", " ", item.get("description") or "").strip()
        if len(description) > 520:
            description = description[:517].rstrip() + "..."
        content = (
            f"{item['title']} is an English-taught {_degree_level_label(item['degree_level'])} at "
            f"{item['university_name']} ({kind}) in {str(item['city']).title()}. "
            f"Credits: {item['credits']} ECTS. Duration: {duration}. "
            + (f"Overview: {description}" if description else "")
        ).strip()
        docs.append({
            "doc_type": "programme",
            "topic": f"{item['title']} at {item['short_name']}",
            "content": content,
            "source_url": item["source_url"],
            "last_verified": item["last_verified"],
        })
    for university, items in by_university.items():
        first = items[0]
        kind = "university of applied sciences (UAS)" if first["institution_type"] == "uas" else "research university"
        programmes = "; ".join(
            f"{item['title']} ({_degree_level_label(item['degree_level'])}, {item['credits']} ECTS)" for item in items
        )
        content = (
            f"{university} is a {kind} in {str(first['city']).title()}. "
            f"In this catalogue it offers {len(items)} English-taught degree programme(s): {programmes}. "
            f"Official institution website: {first['website_url']}. "
            "The catalogue lists degree programmes; individual course mappings in this app currently exist only for Haaga-Helia's ITBBA programme."
        )
        docs.append({
            "doc_type": "university",
            "topic": f"{first['short_name']} - university profile and English-taught programmes",
            "content": content,
            "source_url": first["website_url"],
            "last_verified": first["university_verified"],
        })
    return docs


def _itbba_documents() -> list[dict[str, Any]]:
    """Build retrieval documents for the official-major ITBBA course explorer."""
    try:
        data = json.loads(HAAGA_PILOT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    verified = data.get("snapshot_date") or "2026-12-26"
    source_url = data["source"]["listing_url"]
    majors = data.get("majors", [])
    courses = data.get("courses", [])
    major_names = {major["id"]: major["name"] for major in majors}
    all_ids = set(major_names)
    shared = [c for c in courses if not c.get("majors") or set(c.get("majors", [])) >= all_ids]
    docs: list[dict[str, Any]] = []
    programme = data.get("programme", {})
    paths = "; ".join(f"{m['name']} ({', '.join(m.get('learning_paths', []))})" for m in majors)
    docs.append({
        "doc_type": "itbba_overview",
        "topic": "ITBBA - Business Information Technology at Haaga-Helia overview",
        "content": (
            f"ITBBA is {programme.get('title')} at {data.get('institution')} in {programme.get('campus')}; "
            f"target intake {data.get('target_intake')}. Its four official majors and learning paths are: {paths}. "
            f"The course explorer maps {len(courses)} English-taught course units with {sum(len(c.get('implementations', [])) for c in courses)} published implementations. "
            f"{data.get('scheduling_notice')} Source: Haaga-Helia Peppi Study Guide. This app maps individual courses only for ITBBA, not for every degree programme."
        ),
        "source_url": source_url,
        "last_verified": verified,
    })
    shared_titles = "; ".join(f"{c['title']} ({c.get('credits')})" for c in shared)
    for major in majors:
        specific = [
            c for c in courses
            if major["id"] in c.get("majors", []) and len(c.get("majors", [])) < len(all_ids)
        ]
        specific_titles = "; ".join(f"{c['title']} ({c.get('credits')})" for c in specific)
        docs.append({
            "doc_type": "itbba_major",
            "topic": f"ITBBA {major['name']} major - courses and learning paths",
            "content": (
                f"{major['name']} is an official ITBBA major at Haaga-Helia. Learning paths: {', '.join(major.get('learning_paths', []))}. "
                f"Courses assigned to this major with published implementations ({len(specific)}): {specific_titles}. "
                f"Shared or elective ITBBA courses ({len(shared)}): {shared_titles}. "
                f"{data.get('scheduling_notice')} These are latest published planning data, not a confirmed Autumn 2027 timetable."
            ),
            "source_url": source_url,
            "last_verified": verified,
        })
    for course in courses:
        implementation_bits = []
        for impl in course.get("implementations", [])[:6]:
            implementation_bits.append(
                f"{impl.get('start_date', '?')} to {impl.get('end_date', '?')}: {impl.get('study_mode', 'mode not stated')}; "
                f"{impl.get('enrolment_status', 'status not stated')}; language {impl.get('language', 'not stated')}"
            )
        course_majors = [major_names.get(mid, mid) for mid in course.get("majors", [])]
        assignment = "Shared ITBBA course" if not course_majors or set(course.get("majors", [])) >= all_ids else ", ".join(course_majors)
        docs.append({
            "doc_type": "itbba_course",
            "topic": f"{course['title']} - ITBBA course {course.get('code', '')}",
            "content": (
                f"{course['title']} ({course.get('code', 'code not stated')}) is a {course.get('credits', 'credit amount not stated')} "
                f"ITBBA course in English. Assignment: {assignment}. "
                f"Published implementations in this Peppi snapshot ({len(course.get('implementations', []))}): "
                + ("; ".join(implementation_bits) if implementation_bits else "none in the latest published snapshot")
                + f". {data.get('scheduling_notice')}"
            ),
            "source_url": course.get("official_url") or source_url,
            "last_verified": verified,
        })
    return docs


def retrieve_chunks(conn: sqlite3.Connection, question: str, limit: int = 6) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, topic, content, source_url, last_verified FROM kb_chunks"
    ).fetchall()
    if not rows:
        return []
    base_docs = [{**dict(row), "doc_type": "guide"} for row in rows]
    query_tokens = set(_token_counts(question))
    raw_tokens = set(re.findall(r"[a-z0-9]+", question.lower()))
    if not query_tokens:
        return base_docs[: min(2, len(base_docs))]
    extra_docs: list[dict[str, Any]] = []
    if query_tokens & _CATALOGUE_SIGNALS:
        extra_docs.extend(_catalogue_documents(conn))
    if query_tokens & _ITBBA_SIGNALS:
        extra_docs.extend(_itbba_documents())
    else:
        for doc in _itbba_documents():
            if doc.get("doc_type") in {"itbba_course", "itbba_major"}:
                if len(query_tokens & _token_counts(doc["topic"]).keys()) >= 2:
                    extra_docs.append(doc)
    documents = base_docs + extra_docs
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for index, doc in enumerate(documents):
        topic_counts = _token_counts(doc["topic"])
        content_counts = _token_counts(doc["content"])
        score = 4 * len(query_tokens & topic_counts.keys()) + sum(
            min(3, content_counts[token]) for token in query_tokens if token in content_counts
        )
        # Prefer profile summaries for institution-level questions and actual
        # ITBBA mappings when the student asks about individual courses.
        if "university" in query_tokens and doc.get("doc_type") == "university":
            score += 12
        elif doc.get("doc_type") == "university" and len(query_tokens & topic_counts.keys()) >= 2:
            score += 3
        if "course" in query_tokens and str(doc.get("doc_type", "")).startswith("itbba"):
            score += 8
        if doc.get("doc_type") == "guide" and "apply" in query_tokens and doc["topic"].startswith("application_"):
            score += 25
        if doc.get("topic") == "higher_education_overview" and raw_tokens & {"difference", "compare", "versus", "vs", "mean", "meaning", "types", "many", "number", "count", "finland", "universities"}:
            score += 30
        if doc.get("topic") == "application_accept_enrol" and raw_tokens & {"offer", "offers", "accepted", "accept", "accepting", "enrol", "enroll", "enrolling", "registration"}:
            score += 15
        scored.append((score, index, doc))
    scored.sort(key=lambda item: (-item[0], item[1]))
    top_score = scored[0][0] if scored else 0
    minimum = max(2, int(top_score * 0.8)) if top_score >= 6 else 1
    matched = [doc for score, _, doc in scored[:limit] if score >= minimum]
    return matched if matched else base_docs[: min(2, len(base_docs))]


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


def _gemini_enabled() -> bool:
    if AI_PROVIDER not in {"auto", "gemini", "google"}:
        return False
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def configured_ai_mode(oidc_token: str | None = None) -> str:
    """Describe which answer engine the current deployment/request is configured to use."""
    if _gemini_enabled():
        return f"gemini:{GEMINI_MODEL}"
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


def _call_gemini(question: str, residency: str, chunks: list[dict[str, Any]], api_key: str) -> str | None:
    """Generate a grounded answer through Google AI Studio's Gemini REST API."""
    key = api_key.strip()
    if not key:
        return None
    payload: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": _user_prompt(question, residency, chunks)}]}],
        "generationConfig": {"maxOutputTokens": GEMINI_MAX_OUTPUT_TOKENS},
    }
    if GEMINI_THINKING_LEVEL:
        payload["generationConfig"]["thinkingConfig"] = {"thinkingLevel": GEMINI_THINKING_LEVEL}
    req = urllib.request.Request(
        f"{GEMINI_API_BASE}/models/{GEMINI_MODEL}:generateContent",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-goog-api-key": key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "FinlandStudentHub/0.7",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=GEMINI_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
            return None
        content = candidates[0].get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            return None
        texts = [
            part.get("text", "")
            for part in parts
            if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str)
        ]
        answer = "".join(texts).strip()
        return answer or None
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            raw = exc.read(2048).decode("utf-8", "replace")
            parsed = json.loads(raw)
            error = parsed.get("error", {}) if isinstance(parsed, dict) else {}
            if isinstance(error, dict):
                detail = f" status={str(error.get('status', ''))[:60]} message={str(error.get('message', ''))[:240]}"
        except Exception:
            pass
        logger.warning("Gemini API returned HTTP %s%s", exc.code, detail)
        return None
    except (OSError, TimeoutError, ValueError, http.client.HTTPException) as exc:
        logger.warning("Gemini API request failed: %s", type(exc).__name__)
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


_RANKING_STRUCTURAL = {
    "about", "available", "bachelor", "best", "better", "college", "course", "degree", "education",
    "english", "find", "finland", "finnish", "good", "higher", "institution", "level", "list",
    "master", "name", "offer", "postgraduate", "programme", "recommend", "recommended", "research",
    "school", "show", "study", "taught", "top", "types", "undergraduate", "universities", "university", "uas", "polytechnic",
}


def _catalogue_ranking_answer(conn: sqlite3.Connection, question: str) -> dict[str, Any] | None:
    """Answer institution-list questions deterministically from every catalogue record."""
    lower = question.lower().replace("\u2019", "'")
    if not re.search(r"\b(universit(?:y|ies)|college|colleges|institution|institutions|uas|polytechnic|polytechnics)\b", lower):
        if not re.search(r"\bwhere\b.*\bstudy\b", lower):
            return None
    if not re.search(r"\b(which|what|where|list|show|find|name|give|recommend|best|top)\b", lower):
        return None
    query_tokens = _token_counts(question)
    field_tokens = sorted(token for token in query_tokens if token not in _RANKING_STRUCTURAL)
    if not field_tokens:
        return None
    master = bool(re.search(r"\bmaster(?:'s|s)?\b|\bpostgraduate\b", lower))
    bachelor = bool(re.search(r"\bbachelor(?:'s|s)?\b|\bundergraduate\b", lower))
    level = None
    if master and not bachelor:
        level = {"master"}
    elif bachelor and not master:
        level = {"bachelor"}
    uas_only = bool(re.search(r"\buas\b|universities of applied sciences|university of applied science|applied sciences", lower))
    research_only = bool(re.search(r"\bresearch universit|\bresearch institutions\b", lower))
    institution_type = "uas" if uas_only and not research_only else ("university" if research_only else None)
    try:
        rows = conn.execute(
            """
            SELECT p.title, p.description, p.degree_level, u.name, u.short_name, u.institution_type
            FROM programmes p JOIN universities u ON u.id = p.university_id
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return None
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    matched_count = 0
    for row in rows:
        if level and row["degree_level"] not in level:
            continue
        if institution_type and row["institution_type"] != institution_type:
            continue
        document_tokens = _token_counts(f"{row['title']} {row['description'] or ''}")
        if not all(token in document_tokens for token in field_tokens):
            continue
        matched_count += 1
        key = (row["name"], row["institution_type"])
        if key not in grouped:
            grouped[key] = {"name": row["name"], "count": 0}
        grouped[key]["count"] += 1
    if not grouped:
        return None
    meta = {}
    try:
        meta = json.loads(CATALOGUE_META_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    snapshot = meta.get("snapshot_date", "2026-12-26")
    total_institutions = meta.get("institutions", 36)
    total_programmes = meta.get("programmes", 931)
    terms = " and ".join(f'"{token}"' for token in field_tokens)
    level_label = "master's-level " if level == {"master"} else ("bachelor's-level " if level == {"bachelor"} else "")
    type_label = "UAS" if institution_type == "uas" else ("research university" if institution_type == "university" else "")
    scope = f" for {type_label} institutions" if type_label else ""
    lines = [
        f"Across the full verified catalogue snapshot ({snapshot}), {len(grouped)} institutions offer at least one English-taught {level_label}degree programme whose official title or description matches {terms}. I found {matched_count} matching programme(s) out of {total_programmes} degree offerings at {total_institutions} institutions.",
        "",
    ]
    research = sorted((v["name"], v["count"]) for (name, kind), v in grouped.items() if kind == "university")
    uas = sorted((name, v["count"]) for (name, kind), v in grouped.items() if kind == "uas")
    if research:
        lines.append(f"Research universities ({len(research)}):")
        lines.extend(f"- {name} - {count} matching programme(s)" for name, count in research)
        lines.append("")
    if uas:
        lines.append(f"Universities of applied sciences ({len(uas)}):")
        lines.extend(f"- {name} - {count} matching programme(s)" for name, count in uas)
        lines.append("")
    lines.append(
        f"This is an exhaustive match over the app's {total_programmes} English-taught degree records{scope}, not a ranked or selected sample. "
        "It covers degree-level offerings only, matches programme titles/descriptions, and omits programmes taught only in Finnish or Swedish."
    )
    return {
        "question": question,
        "answer": "\n".join(lines),
        "citations": [{
            "topic": "Studyinfo - official degree catalogue snapshot",
            "source_url": "https://opintopolku.fi/konfo/en/",
            "last_verified": snapshot,
        }],
        "cached": False,
        "model": "catalogue-search",
    }


def answer_question(
    conn: sqlite3.Connection,
    question: str,
    residency: str = "non_eu",
    gateway_token: str | None = None,
) -> dict[str, Any]:
    ranking_answer = _catalogue_ranking_answer(conn, question)
    if ranking_answer is not None:
        return ranking_answer
    namespace = _cache_namespace(conn)
    credential = _gateway_credential(gateway_token)
    use_gemini = _gemini_enabled()
    use_gateway = _remote_ai_enabled(gateway_token) and not use_gemini
    active_model = GEMINI_MODEL if use_gemini else (AI_GATEWAY_MODEL if use_gateway else OLLAMA_MODEL)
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

    if use_gemini:
        llm_answer = _call_gemini(question, residency, chunks, os.getenv("GEMINI_API_KEY", ""))
        engine = GEMINI_MODEL
        if not llm_answer and _remote_ai_enabled(gateway_token):
            # Keep the assistant useful if Gemini is temporarily unavailable or
            # its free quota is exhausted; this uses the separate Gateway credit.
            engine = AI_GATEWAY_MODEL
            q_hash = _question_hash(question, residency, namespace, engine)
            cached_backup = conn.execute(
                "SELECT question, answer, citations_json FROM chat_cache WHERE question_hash = ?",
                (q_hash,),
            ).fetchone()
            if cached_backup:
                return {
                    "question": cached_backup["question"],
                    "answer": cached_backup["answer"],
                    "citations": json.loads(cached_backup["citations_json"]),
                    "cached": True,
                    "model": AI_GATEWAY_MODEL,
                }
            llm_answer = _call_ai_gateway(question, residency, chunks, credential)
    elif use_gateway:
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
