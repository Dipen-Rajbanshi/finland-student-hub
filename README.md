# Finland Student Hub

A small web app that helps international students in Finland move from
application to everyday life: a step-by-step checklist, key deadlines, a
service directory, a guided school and programme explorer, and an AI assistant
grounded in the app's own knowledge base.

The backend is a single FastAPI service with a SQLite database. The frontend is
one self-contained HTML page (vanilla JavaScript, no build step), so the whole
project is easy to run, read and extend.

## Features

| Area | What it does |
| --- | --- |
| **Home** | Needs-based guide titled "Studying in Finland: a guide for international students." Five plain-language help cards: find a degree, apply for a degree, residence permit, student housing, and DVV registration/Kela. Each card gives a direct link and only asks for citizenship inside AI Chat when it affects the answer. The Journey checklist and numbered stage lists are retired. |
| **Application guidelines** | Opened from the Application guidelines help card. Detailed plain-language guidance reviewed 2026-12-28: joint application (usually up to six options, single Studyinfo form, Spring 2027 dates), separate application, rolling/continuous admission, eligibility/documents, €100 non-EU/EEA application fee as stated by Study in Finland, entrance exams including International UAS Exam, results/waiting lists/conditional offers, the one-study-place-per-term rule, accepting and registering/enrolling, post-acceptance steps and the 2027 deadline cards. Includes official links to continue to the application or authority. |
| **Schools** | Three-step explorer. First choose UAS or research universities, then browse every institution of that type, then view all English-taught degree programmes for the selected institution. Selecting an institution scrolls directly to its programme list. Each card shows the official title, degree level, ECTS credits, a brief official description and a link to its Studyinfo page. Clicking a card opens a detailed dialog with the full official overview, study facts, structure and specialisations, career opportunities, tuition and scholarship information where officially published. Includes course search, degree-level filters and a shortlist capped at six choices. |
| **Directory** | Searchable list of official services with categories, links and phone numbers, including crisis lines. |
| **AI Chat (Student Buddy)** | Answers from verified guidance and live catalogue retrieval: degree-programme applications and admissions, 36 university profiles and 931 English-taught degree offerings, the Haaga-Helia ITBBA major/course mapping, plus Migri, DVV, Kela/YTHS, Hoas and HSL notes. Generates a concise grounded answer through Vercel AI Gateway on hosted deployments (or local Ollama in development). Inline numbered citations link only to the sources actually used. During an outage it transparently returns labelled **Verified notes**. |

## Tech stack

- **Backend:** Python 3.13, FastAPI, Pydantic, Jinja2
- **Server:** Uvicorn
- **Storage:** SQLite (`data/app.db`), seeded from `data/seed_content.json`
- **Frontend:** one HTML template with inline CSS and JavaScript
- **Hosted AI:** [Google AI Studio Gemini API](https://ai.google.dev/gemini-api/docs) when `GEMINI_API_KEY` is configured (default `gemini-3.5-flash-lite`, free tier), with [Vercel AI Gateway](https://vercel.com/docs/ai-gateway) `openai/gpt-5-nano` as the existing credited backup/provider
- **Local AI (optional):** [Ollama](https://ollama.com/) running locally, default `llama3.2:3b`
- **Tests:** pytest with FastAPI's `TestClient`

## Project structure

```text
finland-student-hub/
|-- app/
|   |-- __init__.py          # Application version (__version__)
|   |-- main.py              # FastAPI routes and database access
|   |-- services/
|   |   `-- rag.py           # Retrieval, Ollama call, fallback and answer cache
|   `-- templates/
|       `-- index.html       # Entire single-page frontend
|-- data/
|   |-- catalogue_meta.json  # Snapshot date, counts, source and SHA-256 checksum
|   |-- app.db               # Generated SQLite database (not in Git)
|   `-- seed_content.json    # Source of truth for checklist, deadlines, services, KB, schools
|-- docs/
|   |-- MAINTAINING.md       # Tutor-style Git, release, data-refresh and rollback runbook
|   |-- DEPLOYMENT.md        # Vercel production deployment, verification and rollback
|   |-- FEEDBACK.md          # Pilot user tasks and interview questions
|   `-- FUNDING.md           # Indicative costs and ways to keep the service free
|-- vercel.json              # Vercel FastAPI entrypoint data bundling
|-- .github/workflows/       # Automated CI checks and tag-driven GitHub Release workflow
|-- scripts/
|   |-- fetch_study_catalogue.py  # Refreshes universities/programmes from the official Studyinfo API
|   |-- check_frontend.py    # ASCII/glyph checks plus Node syntax check of inline JavaScript
|   `-- seed_db.py           # Rebuilds content tables from seed_content.json
|-- CHANGELOG.md             # User-facing history by semantic version
|-- tests/                   # Automated tests (no network or real DB needed)
|-- requirements.txt         # Runtime dependencies
|-- requirements-dev.txt     # Runtime + test dependencies
`-- README.md
```

## Quick start (Windows PowerShell)

```powershell
cd C:\Users\OWNER\finland-student-hub

# 1. Create and populate a virtual environment (skip if .venv already exists)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Build/refresh the database from the seed file
.\.venv\Scripts\python.exe scripts\seed_db.py

# 3. Start the development server
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. Interactive API documentation is generated by
FastAPI at <http://127.0.0.1:8000/docs>.

On macOS or Linux the same steps work with `.venv/bin/python` instead.

## Versioning, releases and maintenance

Current release: **v0.7.0** (catalogue snapshot 2026-12-26). The
running version and catalogue provenance are visible in the site footer and at
`GET /api/meta`.

- Read [CHANGELOG.md](CHANGELOG.md) for what is included in each release.
- Follow [docs/MAINTAINING.md](docs/MAINTAINING.md) for the complete tutor-style workflow: feature branches, commit style, semantic versions, annotated tags, private remote setup, CI/release workflows, official data refreshes, hotfixes and rollbacks.
- Follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for Vercel production deployment, environment variables, smoke checks, logs and rollback.
- Use [docs/FEEDBACK.md](docs/FEEDBACK.md) for the post-launch pilot test tasks and questions. The footer also links to GitHub issues for feedback.
- Read [docs/FUNDING.md](docs/FUNDING.md) for indicative hosting costs and ethical ways to fund a free service.

Every push to `main` or pull request runs the CI workflow (frontend checks plus
the full pytest suite). Pushing an annotated `v*` tag runs the Release workflow,
which verifies the tag again and creates a GitHub Release. Vercel deployment is
prepared through Vercel's auto-detected FastAPI entrypoint `app/main.py`,
`vercel.json` and `.python-version`. The GitHub repository is connected, so
pushes to `main` automatically create production deployments.

## Configuration

The AI assistant is optional. Everything else works without it.

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_URL` | `http://127.0.0.1:11434/api/chat` | Local Ollama chat endpoint |
| `OLLAMA_MODEL` | `llama3.2:3b` | Model tag sent to Ollama |
| `OLLAMA_TIMEOUT` | `45` | Request timeout in seconds |
| `AI_GATEWAY_MODEL` | `openai/gpt-5-nano` | Fast default covered by the included monthly Gateway credit; `nvidia/nemotron-3.5-lightning-free` is a zero-priced but slower alternative |
| `GEMINI_API_KEY` | unset | Google AI Studio API key. When present, Gemini becomes the primary provider; add only to local environment or Vercel Environment Variables, never Git |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini API model ID; selected because Google lists it as free-tier eligible (limits are shown per project in AI Studio) |
| `GEMINI_TIMEOUT` | `45` | Gemini request timeout in seconds |
| `GEMINI_MAX_OUTPUT_TOKENS` | `1500` | Gemini output budget |
| `GEMINI_THINKING_LEVEL` | `minimal` | Gemini 3.5 Flash-Lite thinking level; reduces thinking overhead |
| `AI_PROVIDER` | `auto` | `auto` prefers Gemini when `GEMINI_API_KEY` is set, otherwise Gateway; use `gateway` to bypass Gemini or `gemini`/`google` to require it when a key exists |
| `AI_GATEWAY_URL` | `https://ai-gateway.vercel.sh/v1` | OpenAI-compatible Gateway base URL |
| `AI_GATEWAY_TIMEOUT` | `90` | Gateway request timeout in seconds |
| `AI_GATEWAY_MAX_TOKENS` | `1500` | Completion budget including hidden reasoning tokens; use about 3000 if selecting the free Nemotron reasoning model |
| `AI_GATEWAY_REASONING_EFFORT` | `minimal` | Provider-agnostic reasoning effort sent to Gateway |
| `AI_GATEWAY_API_KEY` | unset | Optional Gateway API key outside Vercel; on Vercel the per-request OIDC header is preferred |
| `FSH_DISABLE_REMOTE_AI` | unset | Set to `1` to force local Ollama / grounded-notes mode during an incident |
| `FSH_DISABLE_OLLAMA` | `1` on Vercel | Skips the local-only Ollama call on serverless deployments |
| `FSH_CHAT_RATE_LIMIT` | `5` | Max chat requests per client IP, per function instance, per window; matches the observed free-tier per-model pace for the default model |
| `FSH_CHAT_WINDOW_SECONDS` | `60` | Rate-limit window length |
| `FSH_DATA_DIR` | unset | Optional writable directory for the generated runtime SQLite DB. On Vercel it defaults to `/tmp/finland-student-hub` |

To enable generated answers:

```powershell
ollama pull llama3.2:3b
ollama serve
```

On Vercel, the chat route reads the short-lived `x-vercel-oidc-token` request
header and sends it as a bearer credential to AI Gateway. It does not cache that
token. The Vercel team must have OIDC enabled, AI Gateway access, and a valid
payment method for the included monthly credit; Vercel otherwise returns HTTP
403 `customer_verification_required`. An explicit `AI_GATEWAY_API_KEY` can be
used outside Vercel or as an alternative credential.

To enable Google AI Studio as primary provider:

1. Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey) using your own Google account and review the project's free-tier limits.
2. Add `GEMINI_API_KEY` as a Vercel Environment Variable for Production and Preview, then redeploy. Do not paste the key into chat or commit it.
3. `/api/health` should report `ai_mode: "gemini:gemini-3.5-flash-lite"`. If Gemini fails or its quota is exhausted, the backend can use the existing Vercel Gateway credential as a backup and records that answer under the Gateway model key.

Google AI Studio's free tier is subject to project-specific rate limits shown in AI Studio. Under Google's terms, prompts and generated responses sent through unpaid Gemini API quota may be used to improve Google products and machine learning. The chat's privacy warning remains important: do not enter sensitive personal data.

GPT-5 nano is the responsive default because it is covered by the included
monthly Gateway credit at this pilot's tiny volume. The zero-priced
`nvidia/nemotron-3.5-lightning-free` alternative produced a good answer in
testing but took roughly 25 seconds and later exceeded 90 seconds under a
stricter prompt, so it is not the default. If selecting it through
`AI_GATEWAY_MODEL`, raise `AI_GATEWAY_MAX_TOKENS` to about 3000: it is a
reasoning model and a small completion budget can be consumed entirely by
hidden reasoning. Its provider terms say prompts/responses may be retained for
model improvement. Regardless of model, do not submit passports, identity
codes, health details or bank account data. The chat UI warns users not to
enter these and reminds them that generated answers can be wrong and should be
checked against the cited official source. Vercel gives the function a
120-second maximum duration.

If the configured model is unreachable, `/api/chat` still responds with the
closest verified notes and a `fallback-kb` label; the interface says **Verified
notes** and **Model temporarily unavailable**. Fallback answers are never
cached, so real generation resumes automatically when the provider or billing
state is fixed. The public chat endpoint is best-effort rate limited per
instance; additionally configure Vercel Firewall/bot controls or a durable
limiter before high-traffic promotion.

### What Student Buddy can retrieve

- **13 curated guide notes:** the original five everyday-life topics plus eight official-source application/higher-education notes covering routes, deadlines, eligibility, fee, exams, results, acceptance, enrolment and UAS/university differences.
- **Official catalogue context:** 931 English-taught programme records and 36 university profiles generated from the verified SQLite snapshot with official Studyinfo/institution links.
- **ITBBA context:** one programme overview, four official-major summaries and 91 individual course documents from the Peppi mapping. Individual course data exists only for ITBBA; other institutions are degree-level.
- The retriever canonicalises common synonyms (apply/application, course/module, university/UAS/college), routes intent to guide or catalogue/course context, keeps only high-relevance results, and tells the model to cite used chunks as `[1]`, `[2]` and so on. The backend strips raw URLs from generated answers, renumbers citations and returns only the sources actually cited.
- **Exhaustive institution matching:** questions such as “Which universities offer business programmes?” use a deterministic search across every catalogue record instead of the model or a top-N sample. It supports level filters (Bachelor's/Master's) and UAS/research filters, reports every matching institution with its programme count, and is labelled `Catalogue search` / `catalogue-search`. It covers English-taught degree titles and descriptions only.
- **Course coverage is still ITBBA-only.** The public Studyinfo API did not link individual courses in a 105-record sample covering all 36 institutions. A true all-institution course map requires institution-specific connectors; see [docs/COURSE_COVERAGE.md](docs/COURSE_COVERAGE.md).

## API overview

| Method | Path | Query / body | Returns |
| --- | --- | --- | --- |
| `GET` | `/` | – | Single-page frontend |
| `GET` | `/api/health` | – | Readiness: version, DB check, counts, snapshot date and AI mode |
| `GET` | `/api/meta` | – | Application version and catalogue snapshot manifest |
| `GET` | `/api/haaga/pilot` | – | Haaga-Helia ITBBA majors, courses and published implementations |
| `GET` | `/api/journey` | `residency=eu\|non_eu`, `city` | Legacy checklist data retained for API compatibility; no longer shown in the UI |
| `GET` | `/api/deadlines` | `residency=eu\|non_eu` | Application deadlines |
| `GET` | `/api/services` | `city`, `category` | Directory services |
| `GET` | `/api/universities` | `institution_type=all\|university\|uas` | Every institution with its type, city, official website and English-taught programme count |
| `GET` | `/api/programmes` | `institution_type=all\|university\|uas`, `degree_level=all\|bachelor\|master\|bachelor_master`, `university_id`, `q` | English-taught programmes with institution, credits, duration, description and official Studyinfo URL |
| `GET` | `/api/programmes/{oid}` | – | One programme with its full structured `details` object for the detail dialog (404 if unknown) |
| `POST` | `/api/chat` | `{"question": "...", "residency": "non_eu"}` | Generated or fallback answer, citations, `cached` flag and `model` used; HTTP 429 with `Retry-After` when rate limited |

Question length is validated between 2 and 500 characters. Residency, type,
degree-level and institution ID filters are validated by FastAPI (invalid
values return HTTP 422). The Schools page loads `/api/universities` once and
then requests `/api/programmes?university_id=...` only for the selected
institution. `GET /api/health` reports `gateway:<model>` when the current
request carries a usable hosted-AI credential, otherwise the local/fallback
mode.

## How the AI answer cache works

Caching is deliberately conservative because the content is time-sensitive:

- Only successful model-generated answers are stored in `chat_cache`.
- The cache key is a SHA-256 hash of the normalised question, residency,
  model name, a fingerprint of the system prompt, and a fingerprint of the
  current knowledge-base rows, the official programme/university catalogue and
  the ITBBA pilot dataset.
- Changing any of those sources, the model, the prompt or the residency
  therefore starts a fresh answer instead of serving stale text.
- Fallback answers are recomputed on every request and never stored.

Superseded cache rows may remain in `chat_cache`; they are unreachable because
their hash no longer matches. Clear them at any time with
`DELETE FROM chat_cache;`.

## Data and maintenance

- `data/seed_content.json` is the editable source of truth. `data/app.db` is a
  generated file and is intentionally ignored by Git.
- `scripts/seed_db.py` recreates the schema if needed, replaces all content
  tables in a single transaction, and resets their auto-increment counters so
  repeated seeding produces stable IDs. It leaves `chat_cache` untouched; cache
  entries tied to old content simply stop matching.
- Do not hand-edit rows in `app.db` unless you no longer need to rebuild from
  the seed file: the next seed run overwrites them.
- Every content row carries a `last_verified` date and an official
  `source_url`. Information about fees, deadlines and permits changes, so treat
  the seeded content as a starting point and re-check it against the linked
  authorities before relying on it. This project is not an official
  government, Kela, Migri, DVV or institution service.
- Checklist progress and shortlist choices live only in the visitor's browser
  `localStorage` (`fsh_residency`, `fsh_shortlist_oids`).
  Shortlisted programmes are stored by their stable Studyinfo implementation
  OID, so shortlists survive reseeding and catalogue refreshes.

## English-taught programme catalogue

### Schools flow and Haaga-Helia ITBBA majors

Schools follows **choose UAS/research → select an institution from the
dropdown → choose an English-taught degree → explore the degree**. Programme
details load only for the selected institution/degree.

Opening Haaga-Helia's **Bachelor of Business Administration, Business
Information Technology (ITBBA)** loads a major explorer on demand:

- Software Development — Full Stack, Back End and Front End developer paths
- ICT and Business — ICT Solution Consultant and Data Analytics Developer paths
- Digital Services — Digital Services Developer and 3D-developer paths
- ICT Infrastructures and Cloud Services — Cloud Services Specialist path

Selecting a major populates courses mapped from the official Peppi student-group
metadata, plus shared ITBBA courses. Snapshot 2026-12-27: **91 English-taught
course units**, **144 current/upcoming implementations**, with dates, enrolment
status, study mode and official course links. These are the latest published
implementations attached to the ITBBA listing; they are planning data, **not
confirmed Autumn 2027 timetables**. Course-unit narrative details and verified
Autumn 2027 admission guidance remain future enrichment.

Data file: `data/haaga_itbba_pilot.json`; refresh extractor:
`scripts/fetch_haaga_pilot.py` (respects the study guide's crawl-delay when
fetching live); API: `GET /api/haaga/pilot`.

### National degree catalogue

The Schools catalogue is a snapshot of official Studyinfo/Opintopolku data
verified on 2026-12-26:

- **36 institutions:** all 23 Finnish universities of applied sciences and all
  13 research universities.
- **931 English-taught degree offerings:** 294 Bachelor's, 573 Master's and 64
  combined Bachelor's + Master's implementations. UAS Master's degrees are
  included; doctoral and continuing-education offerings are not.

Each offering is an English-named implementation from the Konfo API whose
official teaching-language metadata includes English. Titles, credits,
durations, descriptions and Studyinfo links come from that record. Descriptions
are the opening sentences of the official English text, trimmed to at most 280
characters. Twelve implementations have no usable English prose of their own:
seven use English text from their parent degree, learning outcomes or structured
sections, and five use short curated summaries in `DESCRIPTION_OVERRIDES`. A
factual template is kept only as a last-resort fallback for future refreshes.

The same official records also supply the structured detail content: full
English overview paragraphs, learning outcomes, structured sections (structure
of studies, specialisations, career opportunities, internationalisation, thesis,
further study and similar), study modes and times, tuition and scholarship text
when published in English, possible career titles and keywords. This is stored
per programme in `details_json`. The list endpoint deliberately omits it so
programme lists stay light; `/api/programmes/{oid}` returns it when a learner
opens a programme card. Finnish/Swedish-only prose is never mixed into the
English detail view.

This is a catalogue of degree programmes, not the individual course units
inside each degree. Some official titles include admission-round labels or
specialisations (for example separate application, online studies or double
degree); those are kept verbatim so students can recognise the exact Studyinfo
offering. Always confirm current admissions, fees and requirements on the linked
Studyinfo page. The app is independent and not an official Studyinfo service.

To refresh the snapshot from the public API (network required, standard library
only):

```powershell
.\.venv\Scripts\python.exe scripts\fetch_study_catalogue.py
.\.venv\Scripts\python.exe scripts\seed_db.py
```

The refresh script updates only `universities` and `programmes` in
`data/seed_content.json`; checklist, deadlines, services and knowledge-base
notes are preserved. Seeding an older database automatically replaces the
original demo-only programmes table with the new schema.

## Testing

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

The suite uses temporary SQLite databases and monkeypatches the Ollama call, so
it needs neither a running model nor network access, and it never touches
`data/app.db`.

## Possible next steps

- Re-run the catalogue refresh periodically and add a reminder for rows whose
  `last_verified` date is getting old.
- Add pagination or virtual scrolling if even larger programme lists are needed.
- Move long-term browser-only state behind accounts if multi-device sync is
  needed.
- Add a linter/formatter (for example Ruff) and a CI workflow that runs the
  tests on every push.
