# Changelog

All notable changes to Finland Student Hub are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Planned

- Collect pilot feedback after Vercel deployment.
- Consider an optional donation/supporter feature without paywalling core guidance.

## [0.7.0] - 2026-12-29

### Added

- Google AI Studio Gemini API provider (native `generateContent`), default `gemini-3.5-flash-lite` with minimal thinking. `GEMINI_API_KEY` makes Gemini primary; Vercel Gateway remains the backup and fallback provider. `/api/health` reports `gemini:<model>` or `gateway:<model>`.
- Deterministic **Catalogue search** for broad institution-list questions. “Which universities offer business programmes?” now checks all 931 records and returns every matching institution — 34 institutions and 277 programmes for that query — rather than the earlier six-profile sample.
- Degree-level filters (Bachelor's/Master's), UAS/research-university filters, per-institution match counts and explicit exhaustive-scope wording. Responses use model `catalogue-search`, a clear UI badge and one official catalogue citation.
- [docs/COURSE_COVERAGE.md](docs/COURSE_COVERAGE.md): audit showing only ITBBA has verified course mappings; official national API links were empty across a 105-programme sample spanning all 36 institutions, so an all-institution course map requires per-institution connectors.

### Changed

- Updated documentation for Google AI Studio setup, free-tier data-use caveats and provider fallback behavior.
- Course coverage was not fabricated or inferred: all other institutions remain degree-level until verified study-guide connectors exist.

## [0.6.1] - 2026-12-28

### Changed

- Lowered the default per-client chat limit from 12 to 5 requests per 60-second window. Live verification showed five rapid generated answers succeeded and Vercel's free-tier per-model throttle rejected the sixth until the window reset. The app now returns its own clear retry message before reaching that upstream limit.

## [0.6.0] - 2026-12-28

### Added

- Expanded Student Buddy with verified guidance for the application process: overview, joint application and six-choice rule, separate and rolling applications, eligibility/documents/fee, entrance exams, results and accepting/enrolling.
- Connected retrieval to the official catalogue snapshot: 36 university profiles and 931 English-taught degree programmes, with searchable degree level, field, institution and provenance.
- Connected retrieval to the verified Haaga-Helia ITBBA mapping: overview, four official majors with learning paths, 91 course units and 144 published implementations. Individual course mappings are available only for ITBBA; the rest of the catalogue is degree-level.
- Added prominent quick questions for Applications, Universities and ITBBA courses alongside everyday student-life prompts.

### Changed

- Student Buddy's welcome now describes its real broader scope. When generated answers use the catalogue or ITBBA context, numbered citations point to official Studyinfo, institution or Peppi pages.
- Improved retrieval with query synonyms, institution/course intent routing, a stronger relevance cutoff and dataset-aware cache invalidation. Everyday questions such as Migri funds now retrieve only the directly relevant verified note.
- Added an explicit guard against presenting a partial retrieved list as a complete national list.

## [0.5.0] - 2026-12-28

### Added

- Named the assistant **Student Buddy** with a welcoming introduction that explains the topics it can help with.
- Numbered inline citations in generated answers. The interface displays only the sources the model actually used, with readable topic labels and verification dates.
- A “Student Buddy is checking the verified notes…” status and a disabled **Thinking…** send button while an answer is generating.

### Changed

- Rewrote the grounded-answer prompt to answer directly when verified facts are present, ignore unrelated retrieved notes, cite with numbered markers only, preserve qualifiers such as “generally” and “typically”, and never add unsupported steps or recommendations.
- Cleaned up answer metadata with separate styling and spacing for the AI-status badge and model name.
- Added regression tests for citation filtering/renumbering, uncited generated answers, fallback sources and the new UI hooks.

## [0.4.7] - 2026-12-28

### Changed

- Restored the faster `openai/gpt-5-nano` as the default hosted model after Vercel billing verification made Gateway access work. Its tiny usage is covered by the included $5 monthly Gateway credit at pilot volume.
- Kept `nvidia/nemotron-3.5-lightning-free` as a configurable zero-priced alternative. It produced a sound cited answer in about 25 seconds, but a later stricter-prompt verification exceeded 90 seconds, so it is unsuitable as the responsive default.
- Tuned the default completion budget to 1,500 tokens. Documented that the free reasoning model needs roughly 3,000 tokens because hidden reasoning can consume the entire allowance and return no visible answer.

## [0.4.6] - 2026-12-28

### Fixed

- First real free-model generation verified in production after Vercel billing verification: `nvidia/nemotron-3.5-lightning-free` returned a grounded, cited answer and a repeated identical question was served from cache.
- Tuned Nemotron for grounded answers: 90-second Gateway timeout, 120-second Vercel function duration, `reasoning.effort: minimal`, and a 3,000-token completion budget. The model spent the former 800-token budget entirely on hidden reasoning and returned empty content.
- Strengthened the system prompt so the model must not add facts, office names, steps, recommendations or websites unsupported by the retrieved verified notes.
- Removed all temporary diagnostic response fields. Only sanitized provider errors remain in server logs.

### Notes

- First generation takes roughly 20–30 seconds with the zero-priced reasoning model; repeated cached questions returned in about half a second in the verification run. The UI should communicate that the first answer can take a little time.

## [0.4.1] - 2026-12-28

### Changed

- Switched the hosted default from the paid-credit-eligible `openai/gpt-5-nano` to the zero-priced `nvidia/nemotron-3.5-lightning-free` Gateway model. The model remains configurable through `AI_GATEWAY_MODEL`.
- Added a visible reminder under AI-generated answers: **AI can make mistakes. Verify against the cited official source.**
- Added a chat privacy warning not to enter passport numbers, identity codes, health or financial details, and a corresponding system-prompt rule. The free model provider may retain prompts/responses for model improvement, so the service is not suitable for sensitive personal data.
- Bumped the cache/prompt namespace so answers produced under the previous prompt cannot be reused.

### Deployment note

- The zero price removes Gateway token charges, but the Vercel team verification/payment-method requirement still applies before Gateway generation can be used. This was confirmed against the live deployment: Nemotron also returns HTTP 403 `customer_verification_required` until the team adds a payment method.

## [0.3.3] - 2026-12-28

### Added

- Hosted AI generation through **Vercel AI Gateway** using `openai/gpt-5-nano` and the per-request `x-vercel-oidc-token` credential; no API key is stored in the app.
- `AI_GATEWAY_MODEL`, timeout/token limits and optional API-key configuration; health reports `gateway:<model>` when hosted generation is configured.
- Best-effort sliding-window rate limiting for public chat (12 requests per client IP, per instance, per 60 seconds by default), with HTTP 429 and `Retry-After`.
- Transparent chat answer badges: **AI generated**, **Cached AI answer**, or **Verified notes / Model temporarily unavailable** during outages.
- Regression tests for Gateway request shape, credentials, model-scoped caching, fallback, rate limiting and atomic runtime database recovery.

### Fixed

- Production chat no longer serves only static knowledge-base fallback when Vercel OIDC is available. Real generated answers are cached only when generation succeeds.
- SQLite cold starts on Vercel are atomic: each process seeds a unique temporary file, validates it, then renames it into place; partially seeded `/tmp` databases are repaired. This removes a concurrent-start `no such table` race.
- Gateway failures now log only sanitized HTTP error type/message, never bearer tokens.

### Deployment requirement

- The Vercel team must add a valid payment method before included AI Gateway credits can be used. Until then Vercel returns HTTP 403 `customer_verification_required`; the app stays usable with clearly labelled verified notes.

## [0.2.1] - 2026-12-28

### Fixed

- Vercel routing now follows the FastAPI framework preset contract: `app/main.py` is the auto-detected ASGI entrypoint and no custom rewrite overrides the public request path. Runtime JSON files are bundled for that entrypoint.
- Removed the unused custom `api/index.py` adapter and temporary diagnostics. Added a regression test for the Vercel configuration.

## [0.2.0] - 2026-12-28

### Added

- Added detailed **Application guidelines** researched from official Studyinfo/Opintopolku and Study in Finland sources: joint application limit of six study options and Spring 2027 dates, separate application, rolling/continuous admission, eligibility/documents, 100 EUR non-EU/EEA application fee, entrance exams, result types, binding one-study-place-per-term rule, enrolment and post-acceptance steps, with official application links and 2027 deadline cards. Citizenship/status selection moved into AI Chat only.
- "Nordic Aurora" visual redesign: modern typography, aurora-gradient hero, glass navigation, refined cards, pills, filters and responsive mobile styling.
- Schools uses the guided flow **institution type → institution dropdown → degree programmes → degree detail**.
- Haaga-Helia ITBBA degree detail integrates its four official majors, learning paths, mapped major courses and shared ITBBA courses, loaded only when the degree is opened. Includes **91 English-taught course units**, **144 current/upcoming published implementations**, timing, enrolment status, study mode and official Peppi links, clearly labelled as latest published planning data rather than confirmed Autumn 2027 timetables.
- `GET /api/haaga/pilot` and `scripts/fetch_haaga_pilot.py` for the ITBBA major/course mapping.
- Vercel serverless support: FastAPI preset entrypoint, `vercel.json` data bundling, Python 3.12 marker, `.vercelignore`, and demand-created SQLite in `/tmp` on cold starts.
- Production health/readiness endpoint `GET /api/health`, GZip compression, security headers/CSP, no-store API responses and explicit grounded-fallback mode via `FSH_DISABLE_OLLAMA=1`.
- Footer feedback link and deployment/feedback runbooks.

### Changed

- Home is now a needs-based **"What do you need help with?"** guide with five plain-language cards and direct links: find a degree, application guidelines, residence permit, student housing, and separate DVV/Kela links.
- Retired the Journey checklist, progress bar, numbered stage lists and upfront EU/EEA selection. Home guidance is read-only and needs no user state.
- AI Chat remains a secondary option and retains the optional local Ollama mode in local development.

## [0.1.0] - 2026-12-27

First versioned release. Catalogue data snapshot: **2026-12-26**.

### Added

- Three-step Schools explorer: choose UAS or research universities, browse every institution of that type, then view all English-taught degree programmes for the selected institution.
- Complete official catalogue snapshot: 36 institutions (23 UAS, 13 research universities) and 931 English-taught degree offerings (294 Bachelor's, 573 Master's, 64 combined Bachelor's + Master's).
- Rich programme detail dialog with official overview, study facts, structure, specialisations, career opportunities, further-study information, tuition, scholarships, career titles and keywords.
- `GET /api/programmes/{oid}` programme detail API; list responses stay lightweight.
- Reproducible Studyinfo/Opintopolku catalogue refresh script that writes `data/catalogue_meta.json` with snapshot date, counts and SHA-256 checksum.
- `GET /api/meta` and site footer showing the running application version and catalogue snapshot provenance.
- Automatic scroll from a selected institution to its rendered programme list.
- Course search and degree-level filters within an institution; shortlist persistence uses stable Studyinfo OIDs.
- Frontend static checks, expanded automated tests, GitHub Actions CI and tag-driven release workflows.
- Maintainer runbook and funding guide.

### Changed

- Replaced the original demo-only eight-programme catalogue with the full official English-taught degree catalogue.
- Programme shortlists are stored by Studyinfo implementation OID in `fsh_shortlist_oids`.
- README now documents setup, APIs, caching, data refresh, release process and funding options.

### Fixed

- Fallback AI answers are no longer cached permanently, and cached answers invalidate when the knowledge base, prompt or model changes.
- Database connections always commit or roll back and close.
- Seeding is deterministic, transactional and preserves stable IDs; old demo programme schemas migrate automatically.
- Restored corrupted UI glyphs and hardened browser-storage access.
- Clicking **View Programmes** now visibly brings the programme list into view instead of leaving it below the long institution grid.

### Data

- Source: Studyinfo / Opintopolku Konfo API, Finnish National Agency for Education.
- Catalogue checksum and exact counts: see `data/catalogue_meta.json`.
- Official programme records are the source of programme details. Finnish/Swedish-only prose is not shown in the English detail view.
