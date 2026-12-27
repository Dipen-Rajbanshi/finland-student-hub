"""Refresh universities and English-taught degree programmes from Studyinfo (Opintopolku).

Run from the project root with only the standard library:

    .\\.venv\\Scripts\\python.exe scripts\\fetch_study_catalogue.py

The script reads the public Konfo API used by https://opintopolku.fi/konfo/en/,
keeps English-named implementations whose official metadata lists English as a
teaching language, and updates only the ``universities`` and ``programmes``
sections of data/seed_content.json. Run scripts/seed_db.py afterwards to rebuild
data/app.db. Network access is required; the application itself never calls the
API at runtime and keeps working from the checked-in snapshot.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
SEED_PATH = BASE_DIR / "data" / "seed_content.json"
API_ROOT = "https://opintopolku.fi/konfo-backend"
SEARCH_PATH = "/external/search/koulutukset"
TOTEUTUS_PATH = "/external/toteutus/"
OPPILAITOS_PATH = "/oppilaitos/"
STUDYINFO_PAGE = "https://opintopolku.fi/konfo/en/toteutus/{oid}"
HEADERS = {"User-Agent": "finland-student-hub/1.0 (catalogue refresh)"}
ENGLISH_CODE = "oppilaitoksenopetuskieli_4"
PAGE_SIZE = 200
WORKERS = 8
DESCRIPTION_MAX_LENGTH = 280
MIN_SOURCE_TEXT = 40

# Specific degree types that lead to a Bachelor's and/or Master's award.
# Broad types "amk" and "yo" also contain doctoral and continuing-education records.
DEGREE_TYPES: dict[str, dict[str, str]] = {
    "kandi": {"degree_level": "bachelor", "institution_type": "university"},
    "maisteri": {"degree_level": "master", "institution_type": "university"},
    "kandi-ja-maisteri": {"degree_level": "bachelor_master", "institution_type": "university"},
    "amk-alempi": {"degree_level": "bachelor", "institution_type": "uas"},
    "amk-ylempi": {"degree_level": "master", "institution_type": "uas"},
}

# Two professional qualifications are tagged as amk-alempi by the API but are
# not Bachelor's/Master's degrees, so they are not part of this catalogue.
EXCLUDED_DEGREE_OIDS = {
    "1.2.246.562.13.00000000000000009594",  # Professional teacher education
    "1.2.246.562.13.00000000000000009596",  # Professional guidance counsellor education
}

# Curated presentation data keyed by the official provider organisation OID.
# IDs 1-6 keep the values used by the original project; names and websites are
# taken from the official Konfo institution records at refresh time.
INSTITUTIONS: dict[str, dict[str, Any]] = {
    "1.2.246.562.10.727160772010": {"id": 1, "short_name": "Haaga-Helia", "city": "helsinki", "type": "uas"},
    "1.2.246.562.10.67476956288": {"id": 2, "short_name": "Metropolia", "city": "helsinki", "type": "uas"},
    "1.2.246.562.10.25619624254": {"id": 3, "short_name": "Arcada", "city": "helsinki", "type": "uas"},
    "1.2.246.562.10.39218317368": {"id": 4, "short_name": "UH", "city": "helsinki", "type": "university"},
    "1.2.246.562.10.56753942459": {"id": 5, "short_name": "Aalto", "city": "espoo", "type": "university"},
    "1.2.246.562.10.79559059674": {"id": 6, "short_name": "TUNI", "city": "tampere", "type": "university"},
    "1.2.246.562.10.34676359085": {"id": 7, "short_name": "Centria", "city": "kokkola", "type": "uas"},
    "1.2.246.562.10.64582714578": {"id": 8, "short_name": "Diak", "city": "helsinki", "type": "uas"},
    "1.2.246.562.10.25922247595": {"id": 9, "short_name": "HAMK", "city": "hämeenlinna", "type": "uas"},
    "1.2.246.562.10.69770604747": {"id": 10, "short_name": "Humak", "city": "helsinki", "type": "uas"},
    "1.2.246.562.10.57572539237": {"id": 11, "short_name": "JAMK", "city": "jyväskylä", "type": "uas"},
    "1.2.246.562.10.840465873610": {"id": 12, "short_name": "KAMK", "city": "kajaani", "type": "uas"},
    "1.2.246.562.10.80252743028": {"id": 13, "short_name": "Karelia", "city": "joensuu", "type": "uas"},
    "1.2.246.562.10.84015356136": {"id": 14, "short_name": "LAB", "city": "lappeenranta", "type": "uas"},
    "1.2.246.562.10.2013102114310829376114": {"id": 15, "short_name": "Lapland UAS", "city": "rovaniemi", "type": "uas"},
    "1.2.246.562.10.13803815193": {"id": 16, "short_name": "Laurea", "city": "vantaa", "type": "uas"},
    "1.2.246.562.10.212457094610": {"id": 17, "short_name": "Novia UAS", "city": "vaasa", "type": "uas"},
    "1.2.246.562.10.50880626531": {"id": 18, "short_name": "OAMK", "city": "oulu", "type": "uas"},
    "1.2.246.562.10.38429345754": {"id": 19, "short_name": "SAMK", "city": "pori", "type": "uas"},
    "1.2.246.562.10.83775162874": {"id": 20, "short_name": "Savonia", "city": "kuopio", "type": "uas"},
    "1.2.246.562.10.54453921329": {"id": 21, "short_name": "SeAMK", "city": "seinäjoki", "type": "uas"},
    "1.2.246.562.10.97177880414": {"id": 22, "short_name": "Xamk", "city": "mikkeli", "type": "uas"},
    "1.2.246.562.10.64291752455": {"id": 23, "short_name": "TAMK", "city": "tampere", "type": "uas"},
    "1.2.246.562.10.58083501534": {"id": 24, "short_name": "Turku UAS", "city": "turku", "type": "uas"},
    "1.2.246.562.10.16023324607": {"id": 25, "short_name": "VAMK", "city": "vaasa", "type": "uas"},
    "1.2.246.562.10.444626308710": {"id": 26, "short_name": "HÅ", "city": "mariehamn", "type": "uas"},
    "1.2.246.562.10.31313893492": {"id": 27, "short_name": "Hanken", "city": "helsinki", "type": "university"},
    "1.2.246.562.10.42777795784": {"id": 28, "short_name": "LUT", "city": "lappeenranta", "type": "university"},
    "1.2.246.562.10.38515028629": {"id": 29, "short_name": "UEF", "city": "joensuu", "type": "university"},
    "1.2.246.562.10.91392558028": {"id": 30, "short_name": "JYU", "city": "jyväskylä", "type": "university"},
    "1.2.246.562.10.60320434669": {"id": 31, "short_name": "Lapland", "city": "rovaniemi", "type": "university"},
    "1.2.246.562.10.38417217288": {"id": 32, "short_name": "Oulu", "city": "oulu", "type": "university"},
    "1.2.246.562.10.78305677532": {"id": 33, "short_name": "UTU", "city": "turku", "type": "university"},
    "1.2.246.562.10.74057379666": {"id": 34, "short_name": "Vaasa", "city": "vaasa", "type": "university"},
    "1.2.246.562.10.97096148164": {"id": 35, "short_name": "Uniarts", "city": "helsinki", "type": "university"},
    "1.2.246.562.10.64733493619": {"id": 36, "short_name": "Åbo Akademi", "city": "turku", "type": "university"},
}

# Four English-named offerings publish no English prose anywhere in their
# record. These short, factual summaries are derived from their official titles
# and programme information; all other descriptions come from the API itself.
DESCRIPTION_OVERRIDES: dict[str, str] = {
    "1.2.246.562.17.00000000000000007934": (
        "English-taught double degree Bachelor's programme in music at Novia University of "
        "Applied Sciences, leading to the qualification Bachelor of Culture and Arts, Musician."
    ),
    "1.2.246.562.17.00000000000000023141": (
        "International Master's programme focused on the impacts of climate change on cities, "
        "the urban heat island effect and sustainable urban development. LAB is a partner in "
        "this Erasmus Mundus programme."
    ),
    "1.2.246.562.17.00000000000000040104": (
        "Two-year Erasmus Mundus Joint Master's programme developing the knowledge and skills "
        "needed to design and develop sustainable digital societies, taught across Tallinn "
        "University, Lusófona University and Tampere University."
    ),
    "1.2.246.562.17.00000000000000022363": (
        "Erasmus Mundus Master's programme at LUT University focused on sustainable biomass, "
        "bioproducts and the engineering skills needed for the bio-based economy."
    ),
    "1.2.246.562.17.00000000000000015879": (
        "Re: Play is an English-taught Erasmus Mundus joint Master's programme in art and design "
        "at Aalto University, bringing together students and staff from partner institutions."
    ),
}

DEGREE_LABELS = {
    "bachelor": "Bachelor's degree",
    "master": "Master's degree",
    "bachelor_master": "combined Bachelor's and Master's degree",
}


# --------------------------------------------------------------------------- #
# Pure text / transformation helpers (covered by tests/test_catalogue.py)
# --------------------------------------------------------------------------- #

_BLOCK_TAG_RE = re.compile(
    r"</?(?:p|div|br|li|ul|ol|h[1-6]|tr|td|th|section|article|header|footer|blockquote)\b[^>]*>",
    re.IGNORECASE,
)
_ANY_TAG_RE = re.compile(r"<[^>]+>")


def clean_title(value: str) -> str:
    """Normalise an official title for display without changing its meaning."""
    text = html.unescape(value or "").replace("\u00ad", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def html_to_text(fragment: str | None) -> str:
    """Convert an API HTML fragment into clean single-line plain text."""
    if not fragment:
        return ""
    text = _BLOCK_TAG_RE.sub("\n", fragment)
    text = _ANY_TAG_RE.sub(" ", text)
    text = html.unescape(text).replace("\xa0", " ").replace("\u00ad", "")
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    return " ".join(line for line in lines if line)


def html_to_blocks(fragment: str | None) -> list[str]:
    """Convert an API HTML fragment into readable plain-text paragraphs/lines.

    Unlike html_to_text (used for compact summaries), this preserves paragraph,
    heading and list-item boundaries for the programme detail view.
    """
    if not fragment:
        return []
    text = re.sub(r"<li\b[^>]*>", "\n\u2022 ", fragment, flags=re.IGNORECASE)
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _ANY_TAG_RE.sub(" ", text)
    text = html.unescape(text).replace("\xa0", " ").replace("\u00ad", "")
    blocks = []
    for line in text.splitlines():
        cleaned = re.sub(r"\s+", " ", line).strip()
        if cleaned and cleaned not in ("\u2022", "."):
            blocks.append(cleaned)
    return blocks


def summarize_description(fragment: str | None, max_length: int = DESCRIPTION_MAX_LENGTH) -> str:
    """Return a concise plain-text summary, preferring a complete sentence."""
    text = html_to_text(fragment)
    if len(text) <= max_length:
        return text
    window = text[:max_length]
    boundaries = [m.end() for m in re.finditer(r"[.!?][\"'\u201d\u2019)]?(?=\s)", window)]
    cutoff: int | None = None
    for end in reversed(boundaries):
        if end >= int(max_length * 0.45):
            cutoff = end
            break
    if cutoff is None:
        space = window.rfind(" ")
        cutoff = space if space >= int(max_length * 0.45) else max_length
    summary = text[:cutoff].rstrip(" ,;:-")
    return summary + "\u2026" if summary else text[:max_length]


def is_english_taught(detail: dict[str, Any]) -> bool:
    teaching = ((detail.get("metadata") or {}).get("opetus") or {}).get("opetuskieli") or []
    return any(str(item.get("koodiUri", "")).split("#")[0] == ENGLISH_CODE for item in teaching)


def duration_in_months(detail: dict[str, Any]) -> int | None:
    opetus = (detail.get("metadata") or {}).get("opetus") or {}
    years = opetus.get("suunniteltuKestoVuodet")
    months = opetus.get("suunniteltuKestoKuukaudet")
    if years is None and months is None:
        return None
    try:
        total = int(round(float(years or 0) * 12 + float(months or 0)))
    except (TypeError, ValueError):
        return None
    return total if total > 0 else None


def _english_lisatiedot(detail: dict[str, Any]) -> list[str]:
    items = ((detail.get("metadata") or {}).get("opetus") or {}).get("lisatiedot") or []
    texts = []
    for item in items:
        text = html_to_text((item.get("teksti") or {}).get("en"))
        if text:
            texts.append(text)
    return texts


def build_description(
    detail: dict[str, Any],
    parent_hit: dict[str, Any],
    title: str,
    degree_level: str,
    institution_name: str,
) -> str:
    """Choose the best official English prose, then fall back to a short factual statement."""
    meta = detail.get("metadata") or {}
    own = html_to_text((meta.get("kuvaus") or {}).get("en"))
    goals = html_to_text((meta.get("osaamistavoitteet") or {}).get("en"))
    parent = html_to_text(((parent_hit.get("kuvaus") or {}).get("en")))
    for candidate in (own, goals, parent, *_english_lisatiedot(detail)):
        if len(candidate) >= MIN_SOURCE_TEXT:
            return summarize_description(candidate)
    override = DESCRIPTION_OVERRIDES.get(str(detail.get("oid", "")))
    if override:
        return summarize_description(override)
    fallback = (
        f"English-taught {DEGREE_LABELS.get(degree_level, 'degree')} programme at {institution_name}. "
        "Visit the official Studyinfo page for the curriculum, admission requirements and application dates."
    )
    return summarize_description(fallback)


def _english_names(items: Any) -> list[str]:
    """Extract unique English names from a Konfo code-list such as opetustapa."""
    names: list[str] = []
    for item in items or []:
        name = ((item.get("nimi") or {}).get("en") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def build_details(
    detail: dict[str, Any],
    parent_hit: dict[str, Any],
    title: str,
    degree_level: str,
    institution_name: str,
) -> dict[str, Any]:
    """Build the structured detail payload stored for the programme dialog.

    Everything is extracted from the official English fields of the Studyinfo
    record. Finnish/Swedish-only prose is never shown in this English catalogue.
    """
    meta = detail.get("metadata") or {}
    opetus = meta.get("opetus") or {}
    goals_blocks = html_to_blocks((meta.get("osaamistavoitteet") or {}).get("en"))
    parent_blocks = html_to_blocks((parent_hit.get("kuvaus") or {}).get("en"))
    extra_sections: list[dict[str, Any]] = []
    for item in opetus.get("lisatiedot") or []:
        title_text = (((item.get("otsikko") or {}).get("nimi") or {}).get("en") or "Further information").strip()
        blocks = html_to_blocks((item.get("teksti") or {}).get("en"))
        if blocks:
            extra_sections.append({"title": title_text, "paragraphs": blocks})

    def total(blocks: list[str]) -> int:
        return len(" ".join(blocks))

    overview: list[str] = []
    overview_source = ""
    learning_outcomes: list[str] = []
    candidates = [
        ("overview", html_to_blocks((meta.get("kuvaus") or {}).get("en"))),
        ("goals", goals_blocks),
        ("parent", parent_blocks),
    ]
    for source, blocks in candidates:
        if total(blocks) >= MIN_SOURCE_TEXT:
            overview, overview_source = blocks, source
            break
    for section in extra_sections:
        if overview:
            break
        if total(section["paragraphs"]) >= MIN_SOURCE_TEXT:
            overview, overview_source = section["paragraphs"], "section:" + section["title"]
            break
    override = DESCRIPTION_OVERRIDES.get(str(detail.get("oid", "")))
    if not overview and override:
        overview, overview_source = [override], "override"
    if not overview:
        fallback = (
            f"English-taught {DEGREE_LABELS.get(degree_level, 'degree')} programme at {institution_name}. "
            "Visit the official Studyinfo page for the curriculum, admission requirements and application dates."
        )
        overview, overview_source = [fallback], "fallback"
    if overview_source == "overview" and total(goals_blocks) >= MIN_SOURCE_TEXT:
        learning_outcomes = goals_blocks

    sections = [
        section for section in extra_sections
        if overview_source != "section:" + section["title"]
    ]
    tuition = html_to_blocks((opetus.get("maksullisuusKuvaus") or {}).get("en"))
    scholarships = html_to_blocks((((opetus.get("apuraha") or {}).get("kuvaus") or {}).get("en")))
    career_titles = _unique_strings(
        str(item.get("arvo", "")).strip()
        for item in meta.get("ammattinimikkeet") or []
        if isinstance(item, dict) and item.get("kieli") == "en"
    )
    keywords = _unique_strings(
        re.sub(r"\s+", " ", str(item.get("arvo", ""))).strip()
        for item in meta.get("asiasanat") or []
        if isinstance(item, dict) and item.get("kieli") == "en"
    )[:20]
    modified = str(detail.get("modified") or "")
    return {
        "overview": overview,
        "learning_outcomes": learning_outcomes,
        "sections": sections,
        "study_modes": _english_names(opetus.get("opetustapa")),
        "study_times": _english_names(opetus.get("opetusaika")),
        "tuition": tuition,
        "scholarships": scholarships,
        "career_titles": career_titles,
        "keywords": keywords,
        "record_updated": modified[:10] if re.match(r"\d{4}-\d{2}-\d{2}", modified) else "",
    }


def _unique_strings(values: Any) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


def _normalise_website(url: str) -> str:
    url = (url or "").strip()
    if url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    return url


def build_catalogue(
    search_results: dict[str, list[dict[str, Any]]],
    details_by_oid: dict[str, dict[str, Any]],
    institution_records: dict[str, dict[str, Any]],
    verified_on: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Turn raw API payloads into seed-ready universities and programmes."""
    institutions: list[dict[str, Any]] = []
    org_to_university: dict[str, dict[str, Any]] = {}
    for org_oid, extra in INSTITUTIONS.items():
        raw = institution_records.get(org_oid)
        if not raw:
            raise ValueError(f"Missing official institution record for {org_oid}")
        raw_type = str(((raw.get("oppilaitostyyppi") or {}).get("koodiUri")) or "")
        derived_type = {"oppilaitostyyppi_41": "uas", "oppilaitostyyppi_42": "university"}.get(raw_type)
        if derived_type != extra["type"]:
            raise ValueError(f"Unexpected institution type for {org_oid}: {raw_type}")
        name = ((raw.get("nimi") or {}).get("en") or "").strip()
        www = (((raw.get("oppilaitos") or {}).get("metadata") or {}).get("wwwSivu") or {})
        website = _normalise_website(((www.get("url") or {}).get("en")) or "")
        if not name or not website.startswith("https://"):
            raise ValueError(f"Incomplete official institution record for {org_oid}")
        institution = {
            "id": extra["id"],
            "oid": org_oid,
            "name": name,
            "short_name": extra["short_name"],
            "institution_type": derived_type,
            "city": extra["city"],
            "website_url": website,
            "last_verified": verified_on,
        }
        institutions.append(institution)
        org_to_university[org_oid] = institution
    institutions.sort(key=lambda item: item["id"])
    if [item["id"] for item in institutions] != list(range(1, len(institutions) + 1)):
        raise ValueError("Institution IDs must be contiguous starting at 1")

    programmes: list[dict[str, Any]] = []
    for degree_type, hits in search_results.items():
        degree_level = DEGREE_TYPES[degree_type]["degree_level"]
        for hit in hits:
            parent_oid = str(hit.get("oid", ""))
            if parent_oid in EXCLUDED_DEGREE_OIDS:
                continue
            for implementation in hit.get("toteutukset") or []:
                toteutus_oid = str(implementation.get("toteutusOid", ""))
                listed_name = (implementation.get("toteutusNimi") or {}).get("en")
                if not toteutus_oid or not listed_name:
                    continue
                detail = details_by_oid.get(toteutus_oid)
                if not detail or detail.get("tila") != "julkaistu" or not is_english_taught(detail):
                    continue
                title = clean_title((detail.get("nimi") or {}).get("en") or listed_name)
                org_oid = str(implementation.get("oppilaitosOid", ""))
                university = org_to_university.get(org_oid)
                if not university:
                    raise ValueError(f"Unmapped provider organisation {org_oid} for {toteutus_oid}")
                credits_raw = hit.get("opintojenLaajuusNumero")
                credits = int(round(float(credits_raw))) if credits_raw is not None else None
                programmes.append(
                    {
                        "oid": toteutus_oid,
                        "university_id": university["id"],
                        "title": title,
                        "degree_level": degree_level,
                        "credits": credits,
                        "duration_months": duration_in_months(detail),
                        "description": build_description(detail, hit, title, degree_level, university["name"]),
                        "details": build_details(detail, hit, title, degree_level, university["name"]),
                        "source_url": STUDYINFO_PAGE.format(oid=toteutus_oid),
                        "last_verified": verified_on,
                    }
                )

    programmes.sort(key=lambda item: (item["university_id"], item["title"].casefold(), item["oid"]))
    if len({item["oid"] for item in programmes}) != len(programmes):
        raise ValueError("Duplicate implementation OIDs in catalogue")
    for item in programmes:
        if not item["title"] or not item["description"]:
            raise ValueError(f"Missing title or description for {item['oid']}")
    return institutions, programmes


def build_catalogue_meta(
    institutions: list[dict[str, Any]],
    programmes: list[dict[str, Any]],
    verified_on: str,
) -> dict[str, Any]:
    """Describe the exact catalogue snapshot so releases and deployments are traceable."""
    canonical = json.dumps(
        {"universities": institutions, "programmes": programmes},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    institution_types = Counter(item["institution_type"] for item in institutions)
    degree_levels = Counter(item["degree_level"] for item in programmes)
    return {
        "schema_version": 1,
        "snapshot_date": verified_on,
        "source": "Studyinfo / Opintopolku (Finnish National Agency for Education)",
        "source_url": "https://opintopolku.fi/konfo/en/",
        "api_root": API_ROOT,
        "institutions": len(institutions),
        "programmes": len(programmes),
        "by_institution_type": {
            "uas": institution_types.get("uas", 0),
            "university": institution_types.get("university", 0),
        },
        "by_degree_level": {
            "bachelor": degree_levels.get("bachelor", 0),
            "master": degree_levels.get("master", 0),
            "bachelor_master": degree_levels.get("bachelor_master", 0),
        },
        "checksum_sha256": hashlib.sha256(canonical).hexdigest(),
    }


# --------------------------------------------------------------------------- #
# Network layer
# --------------------------------------------------------------------------- #

def _get_json(url: str, timeout: int = 60, attempts: int = 5) -> Any:
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # network, HTTP and JSON errors are all retryable here
            last = exc
            time.sleep(1 + attempt * 1.5)
    raise RuntimeError(f"Could not fetch {url}: {last}")


def fetch_search_results() -> dict[str, list[dict[str, Any]]]:
    results: dict[str, list[dict[str, Any]]] = {}
    for degree_type in DEGREE_TYPES:
        page, hits, total = 1, [], None
        while True:
            params = {
                "koulutustyyppi": degree_type,
                "opetuskieli": ENGLISH_CODE,
                "lng": "en",
                "sort": "name",
                "order": "asc",
                "size": PAGE_SIZE,
                "page": page,
            }
            data = _get_json(f"{API_ROOT}{SEARCH_PATH}?{urllib.parse.urlencode(params)}")
            if total is None:
                total = int(data.get("total") or 0)
            batch = data.get("hits") or []
            hits.extend(batch)
            print(f"  search {degree_type}: page {page}, {len(hits)}/{total}", flush=True)
            if not batch or len(hits) >= total:
                break
            page += 1
        results[degree_type] = hits
    return results


def fetch_catalogue(workers: int = WORKERS) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    print("Fetching degree search results from Studyinfo...", flush=True)
    search_results = fetch_search_results()
    toteutus_oids: list[str] = []
    org_oids: set[str] = set()
    for hits in search_results.values():
        for hit in hits:
            if str(hit.get("oid")) in EXCLUDED_DEGREE_OIDS:
                continue
            for implementation in hit.get("toteutukset") or []:
                if not (implementation.get("toteutusNimi") or {}).get("en"):
                    continue
                toteutus_oids.append(str(implementation["toteutusOid"]))
                org_oids.add(str(implementation["oppilaitosOid"]))
    toteutus_oids = list(dict.fromkeys(toteutus_oids))
    print(f"Fetching details for {len(toteutus_oids)} English-named implementations...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        details = dict(zip(toteutus_oids, pool.map(lambda oid: _get_json(f"{API_ROOT}{TOTEUTUS_PATH}{oid}"), toteutus_oids)))
    print(f"Fetching {len(org_oids)} official institution records...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        records = dict(zip(sorted(org_oids), pool.map(lambda oid: _get_json(f"{API_ROOT}{OPPILAITOS_PATH}{oid}"), sorted(org_oids))))
    return search_results, details, records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed-file", type=Path, default=SEED_PATH, help="Seed JSON file to update in place")
    parser.add_argument("--date", default=dt.date.today().isoformat(), help="last_verified date to record (YYYY-MM-DD)")
    args = parser.parse_args(argv)
    seed_path: Path = args.seed_file
    payload = json.loads(seed_path.read_text(encoding="utf-8-sig"))
    search_results, details, records = fetch_catalogue()
    institutions, programmes = build_catalogue(search_results, details, records, args.date)
    payload["universities"] = institutions
    payload["programmes"] = programmes
    temp_path = seed_path.with_suffix(seed_path.suffix + ".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_path.replace(seed_path)
    meta = build_catalogue_meta(institutions, programmes, args.date)
    meta_path = seed_path.with_name("catalogue_meta.json")
    temp_meta = meta_path.with_suffix(".json.tmp")
    temp_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_meta.replace(meta_path)
    types = Counter(item["institution_type"] for item in institutions)
    levels = Counter(item["degree_level"] for item in programmes)
    print(f"Updated {seed_path}")
    print(f"  institutions: {len(institutions)} ({types['uas']} UAS, {types['university']} research universities)")
    print(f"  programmes:   {len(programmes)} ({levels['bachelor']} bachelor's, {levels['master']} master's, {levels['bachelor_master']} combined)")
    print(f"  snapshot:     {args.date} sha256={meta['checksum_sha256'][:16]}...")
    print("Next: run scripts/seed_db.py to rebuild data/app.db")
    return 0


if __name__ == "__main__":
    sys.exit(main())
