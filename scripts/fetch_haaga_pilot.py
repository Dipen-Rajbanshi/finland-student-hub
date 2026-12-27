"""Build the Haaga-Helia ITBBA individual-course pilot snapshot from the official Peppi study guide.

The public study guide lists English-taught implementations attached to the
Bachelor's Degree Programme in Business Information Technology (ITBBA), Pasila.
This script keeps implementations that have not yet ended and whose teaching
language is English. It is a planning snapshot of the latest published offerings,
NOT a claim that these dates apply to the Autumn 2027 intake.

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\fetch_haaga_pilot.py
    .\\.venv\\Scripts\\python.exe scripts\\fetch_haaga_pilot.py --source-file cached.html
"""
from __future__ import annotations

import argparse
import datetime as dt
import html as html_mod
import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "haaga_itbba_pilot.json"
LISTING_URL = "https://opinto-opas.haaga-helia.fi/131320/en/13353/135400?lang=en"
COURSE_URL = "https://opinto-opas.haaga-helia.fi/course/{code}?lang=en"
PROGRAMME_URL = "https://www.haaga-helia.fi/en/degree-programme-business-information-technology"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; FinlandStudentHub/0.1; course-catalogue refresh)"}

# Official ITBBA "Majors (Specializations)" and learning paths published on the
# programme page (official English names). Group descriptions on implementation
# cards use these names or their Finnish equivalents.
MAJORS = [
    {"id": "software-development", "name": "Software Development", "learning_paths": ["Full Stack developer", "Back End developer", "Front End developer"]},
    {"id": "ict-business", "name": "ICT and Business", "learning_paths": ["ICT Solution Consultant", "Data Analytics Developer"]},
    {"id": "digital-services", "name": "Digital Services", "learning_paths": ["Digital Services Developer", "3D-developer"]},
    {"id": "cloud-services", "name": "ICT Infrastructures and Cloud Services", "learning_paths": ["Cloud Services Specialist"]},
]
MAJOR_MARKERS = {
    "software-development": ("software development", "ohjelmistokehitys"),
    "ict-business": ("ict and business", "ict ja liiketoiminta"),
    "digital-services": ("digital services", "digitaaliset palvelut"),
    "cloud-services": ("ict infrastructure and cloud services", "ict infra ja pilvipalvelut"),
}


def majors_for_groups(groups: list[dict]) -> list[str]:
    """Map official student-group titles to ITBBA majors named on the implementation card."""
    found = set()
    for group in groups:
        description = group.get("description", "").lower()
        for major_id, markers in MAJOR_MARKERS.items():
            if any(marker in description for marker in markers):
                found.add(major_id)
    return sorted(found)


def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as response:
        body = response.read().decode("utf-8", "replace")
    match = re.search(r"var v = \(([^)]+)\)\.toString\(16\)", body)
    if match and "_oo_ses=" in body:
        cookie = "_oo_ses=" + format(eval(match.group(1)), "x")
        req = urllib.request.Request(url, headers={**HEADERS, "Cookie": cookie})
        with urllib.request.urlopen(req, timeout=60) as response:
            return response.read().decode("utf-8", "replace")
    return body


def _text(fragment: str) -> str:
    value = re.sub(r"<[^>]+>", " ", fragment or "")
    return re.sub(r"\s+", " ", html_mod.unescape(value).replace("\xa0", " ")).strip()


def parse_listing(source: str, today: dt.date) -> list[dict]:
    """Extract active English-taught implementations from the official ITBBA listing HTML."""
    implementations = []
    marker = "opas-card  realization_realization_"
    for part in source.split(marker)[1:]:
        part = part.split("</div>\n</div>\n</div>", 1)[0]
        href = re.search(r'href="([^"]+)"', part)
        title = re.search(r"<h3>(.*?)</h3>", part, flags=re.S)
        code_match = re.search(r'class="col-md-12 card-subtitle">(.*?)</div>', part, flags=re.S)
        timing = re.search(r"Timing</div>\s*(.*?)</div>", part, flags=re.S)
        if not (href and title and code_match and timing):
            continue
        status = re.search(r'<div class="col-md-6 col-sm-12 text-md-end">(.*?)</div>', part, flags=re.S)
        after_status = part[status.end():] if status else part
        mode = re.search(r'<div class="col-md-6 col-sm-12">(.*?)</div>', after_status, flags=re.S)
        mode_parts = [p.strip() for p in _text(mode.group(1)).split("•")] if mode else []
        study_mode = mode_parts[0] if mode_parts else ""
        language = mode_parts[1] if len(mode_parts) > 1 else ""
        dates = re.search(r"(\d{2}\.\d{2}\.\d{4})\s*-\s*(\d{2}\.\d{2}\.\d{4})", _text(timing.group(1)))
        if not dates or language != "English":
            continue
        start = dt.datetime.strptime(dates.group(1), "%d.%m.%Y").date()
        end = dt.datetime.strptime(dates.group(2), "%d.%m.%Y").date()
        if end < today:
            continue
        code = _text(code_match.group(1))
        raw_title = _text(title.group(1))
        credits_match = re.search(r"^(.*?)\s*\(([^)]*cr)\)\s*$", raw_title)
        badges = [
            {"badge": _text(m.group(2)), "description": html_mod.unescape(m.group(1)).strip()}
            for m in re.finditer(r'<div class="badge badge-info p-1"\s*title="([^"]+)">(.*?)</div>', part, flags=re.S)
        ]
        majors = majors_for_groups(badges)
        implementations.append({
            "id": code,
            "course_code": code.rsplit("-", 1)[0],
            "title": raw_title,
            "course_name": credits_match.group(1) if credits_match else raw_title,
            "credits_text": credits_match.group(2) if credits_match else "",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "enrolment_status": _text(status.group(1)) if status else "",
            "study_mode": study_mode,
            "language": language,
            "groups": badges,
            "majors": majors,
            "official_url": html_mod.unescape(href.group(1)),
        })
    return implementations


def build_payload(implementations: list[dict], snapshot_date: str) -> dict:
    grouped: dict[str, dict] = {}
    for item in implementations:
        code = item["course_code"]
        course = grouped.setdefault(code, {
            "code": code,
            "title": item["course_name"],
            "credits": item["credits_text"],
            "language": "English",
            "official_url": COURSE_URL.format(code=code),
            "description": "",
            "implementations": [],
        })
        course["implementations"].append({k: v for k, v in item.items() if k not in {"course_code", "course_name", "credits_text", "title"}})
    courses = sorted(grouped.values(), key=lambda c: c["title"].casefold())
    for course in courses:
        course["implementations"].sort(key=lambda i: (i["start_date"], i["id"]))
        course["majors"] = sorted({m for item in course["implementations"] for m in item["majors"]})
    return {
        "schema_version": 1,
        "snapshot_date": snapshot_date,
        "institution": "Haaga-Helia University of Applied Sciences",
        "programme": {"code": "ITBBA", "title": "Bachelor of Business Administration, Business Information Technology", "campus": "Pasila, Helsinki"},
        "target_intake": "Autumn 2027",
        "scheduling_notice": "Latest officially published English-taught implementations attached to the ITBBA programme listing. These are planning data; Haaga-Helia has not yet published confirmed Autumn 2027 timetables in this snapshot.",
        "source": {"name": "Haaga-Helia Peppi Study Guide", "listing_url": LISTING_URL},
        "majors": MAJORS,
        "courses": courses,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-file", type=Path)
    parser.add_argument("--date", default=dt.date.today().isoformat())
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    source = args.source_file.read_text(encoding="utf-8") if args.source_file else _fetch(LISTING_URL)
    active = parse_listing(source, dt.date.fromisoformat(args.date))
    payload = build_payload(active, args.date)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {args.out}: {len(payload['courses'])} courses, {len(active)} current/upcoming English implementations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
