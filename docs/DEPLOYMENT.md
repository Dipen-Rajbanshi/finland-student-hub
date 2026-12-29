# Deploying Finland Student Hub on Vercel

The app is configured as a Vercel Python serverless function with FastAPI. No separate frontend build is required.

## How the deployment works

- Vercel's **FastAPI** framework preset auto-detects the `FastAPI` instance named `app` in `app/main.py` and runs it as the single function handling all routes.
- `vercel.json` configures that entrypoint (`app/main.py`) to include `data/*.json` in the function bundle. Do **not** add a catch-all rewrite or another framework entrypoint: the fastapi preset takes precedence over files under `api/` and a rewrite to a different path changes the request path FastAPI sees.
- `.python-version` selects Python 3.12 for the Vercel runtime; local development uses 3.13.
- Vercel's deployed bundle is read-only. On first database request an instance seeds a unique temp SQLite file, validates it, then atomically renames it to `/tmp/finland-student-hub/app.db`. Concurrent cold starts therefore cannot expose a partially seeded DB.
- Small browser state such as shortlisted programmes stays in the visitor's `localStorage`.
- `chat_cache` is ephemeral on Vercel. Cold starts or different instances do not share it.
- With `FSH_DISABLE_OLLAMA=1`, AI Chat skips the local-only Ollama call. If `GEMINI_API_KEY` is configured, Gemini API is primary; otherwise Vercel AI Gateway uses the per-request OIDC header (`openai/gpt-5-nano`, covered by included credit). A Gemini outage falls back to Gateway when OIDC is available, then to labelled verified notes. Fallback replies are never cached. The UI warns students not to enter sensitive identifiers, health or financial details.

## Deploy via Vercel dashboard

1. Sign in to Vercel with the GitHub account that owns `Dipen-Rajbanshi/finland-student-hub`.
2. Choose **Add New → Project** and import the GitHub repository.
3. Framework preset: **FastAPI** (auto-detected). Root directory: `./`. Leave build/output settings at their defaults; Vercel detects `app/main.py` and installs `requirements.txt`.
4. Add environment variables:
   - `FSH_DISABLE_OLLAMA` = `1` — skip the local-only model on Vercel.
   - Do not set `OLLAMA_URL` on Vercel unless you later host a reachable model service.
   - Optional primary provider: `GEMINI_API_KEY` from Google AI Studio. Gemini becomes primary when this secret exists. Model defaults to `gemini-3.5-flash-lite`; tune with `GEMINI_MODEL`, `GEMINI_TIMEOUT`, `GEMINI_MAX_OUTPUT_TOKENS`, `GEMINI_THINKING_LEVEL`. Set `AI_PROVIDER=gateway` to bypass Gemini or `gemini` to require it.
   - Optional: `AI_GATEWAY_MODEL` to choose another Gateway model (default is `openai/gpt-5-nano`); `FSH_CHAT_RATE_LIMIT` / `FSH_CHAT_WINDOW_SECONDS` to tune per-instance throttling.
   - `FSH_DATA_DIR` is optional. Without it, Vercel's `VERCEL` environment variable selects `/tmp/finland-student-hub`.
5. Click **Deploy** and wait for the production URL, normally `https://<project>.vercel.app`.

Alternatively, with the Vercel CLI authenticated locally: `npx vercel` for preview and `npx vercel --prod` for production. The dashboard GitHub integration is preferable initially because every push can create a preview deployment.

## First deployment checks

Open these URLs after deployment:

| URL | Expected |
| --- | --- |
| `/api/health` | `status: ok`, `version: 0.7.0`, 36 universities, 931 programmes, `gemini:gemini-3.5-flash-lite` when Google is configured, otherwise `gateway:openai/gpt-5-nano` |
| `/api/meta` | version `0.7.0`, snapshot date `2026-12-26`, 64-character checksum |
| `/` | Modern guide with "What do you need help with?" and no Journey tab |
| `/api/universities` | 36 institutions |
| `/api/programmes?university_id=1` | 20 Haaga-Helia English-taught degree offerings |
| `/api/haaga/pilot` | 4 majors, 91 courses, 144 implementations |

### Option A — Google AI Studio Gemini API

1. Sign in to [Google AI Studio](https://aistudio.google.com/apikey) and create a Gemini API key in a project you control.
2. In Vercel → project → Settings → Environment Variables, add `GEMINI_API_KEY` for Production and Preview. Never send the key in chat or commit it.
3. Redeploy after adding/changing environment variables. `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`, which Google currently lists with free-tier input/output; check the rate limits shown for your project in AI Studio.
4. Confirm `/api/health` reports `ai_mode: "gemini:gemini-3.5-flash-lite"` and a fresh chat answer reports `model: "gemini-3.5-flash-lite"`.
5. If Gemini errors or hits its free quota, the app tries the existing Gateway credential as backup. Runtime Logs contain only sanitized `Gemini API returned HTTP ...` information, not the key.
6. Review Google's terms: unpaid Gemini API inputs/outputs may be used to improve Google products. Keep the sensitive-data warning visible.

### Option B — Vercel AI Gateway

AI Gateway authentication is automatic on Vercel through OIDC, but Vercel requires team verification before the included monthly credit can be used.

1. Open **Vercel Dashboard → your team → AI Gateway → Add credit card** (or follow the link in the `customer_verification_required` error). This verification is still required even though the default model itself has zero usage charge.
2. Keep a sensible Gateway budget/spend limit so the pilot cannot exceed the included credit unexpectedly.
3. No source-code secret is required. Redeploy is not needed after adding the card; simply retry the chat.
4. Confirm a fresh question returns `model: "openai/gpt-5-nano"`, `cached: false`, and a generated answer. A second identical request may return `cached: true`.
5. If the response says **Verified notes / Model temporarily unavailable**, inspect **Logs → Runtime Logs** for a sanitized line such as `AI Gateway returned HTTP 403 type=customer_verification_required ...`. HTTP 403 can also mean the selected model is not free-tier eligible; choose a free-tier model or add credits. HTTP 402 means credits/budget are exhausted; HTTP 429 is an upstream rate limit.

The public chat route is best-effort limited to 5 requests per client IP per 60-second window per function instance by default. This matches the observed free-tier per-model pace: during verification the first five generated answers succeeded rapidly, the sixth was throttled upstream, and generation recovered after the window reset. When the app limiter fires it returns a clear HTTP 429 with `Retry-After`; when the upstream limiter fires first the response is a transparently labelled verified-notes fallback. For a larger launch, add a durable limiter or Vercel Firewall rule and monitor Gateway spend.

The default GPT-5 nano is covered by the $5 included monthly Gateway credit at this pilot's volume. The zero-priced `nvidia/nemotron-3.5-lightning-free` alternative returned a sound cited answer in about 25 seconds, but later exceeded a 90-second timeout with a stricter prompt. It is not the production default. If you opt into it, raise `AI_GATEWAY_MAX_TOKENS` from 1500 to about 3000: the reasoning model spent an 800-token budget entirely on hidden reasoning and returned empty content. `vercel.json` sets `maxDuration: 120` and the Gateway client waits up to 90 seconds. Its provider may retain prompts for model improvement. Repeated identical questions are cached and returned much faster.

Then test by hand:

1. **Home:** DVV registration and Kela are direct links in the same card; no EU/EEA choice appears before browsing.
2. **Application guidelines:** card opens the full guide; the 2027 deadline cards render inside it; official application/acceptance links open.
3. **Schools:** choose UAS → select Haaga-Helia from the dropdown → Business Information Technology appears → open it → choose a major such as Software Development → courses populate; official links open.
4. **Other institution:** choose a research university such as Aalto → open a degree → generic official programme details dialog works.
5. **Directory:** search and category chips work; Housing card opens the housing category.
6. **AI Chat:** the page introduces **Student Buddy**. Ask a new question. The answer badge says **AI generated** and shows the configured model — `gemini-3.5-flash-lite` when Google is configured, otherwise `openai/gpt-5-nano`. An identical repeated question may show **Cached AI answer**. Generated answers use numbered inline citations, and **Sources used** lists only the cited sources. On provider failure it instead says **Verified notes** and **Model temporarily unavailable**, and that reply is not cached.

   Test the wider scope with questions such as “How do I apply for a degree?”, “Tell me about Haaga-Helia University of Applied Sciences”, “Which courses are in the Software Development major at ITBBA?” and “How much money do I need for a student residence permit?”. The application question should retrieve official guidance, the university question a complete profile, the ITBBA question the Peppi mapping, and the funds question only Migri.

   “Which universities offer business programmes?” is a deterministic **Catalogue search**, not an LLM answer. It must show `model: "catalogue-search"`, list all 34 matching institutions (13 research universities + 21 UAS) and say 277 matching programmes out of 931. “Which universities offer English-taught master's programmes in business?” must apply the level filter across all records (currently 32 institutions, 164 programmes). Individual course mappings exist only for ITBBA; see [COURSE_COVERAGE.md](COURSE_COVERAGE.md).
7. **Mobile:** open the deployed URL on a phone-width viewport; bottom navigation, cards, modal and tables remain usable.

CLI smoke checks:

```powershell
curl.exe -sS https://YOUR-DEPLOYMENT.vercel.app/api/health
curl.exe -sS https://YOUR-DEPLOYMENT.vercel.app/api/meta
```

## Logs and monitoring

- Vercel dashboard → project → **Logs** shows function invocations and cold-start output such as `Seeded /tmp/finland-student-hub/app.db`.
- Use an external uptime monitor on `/api/health`; it should return HTTP 200.
- Vercel preview deployments are useful before promoting a change; production is normally the `main` branch or promoted deployment.

## Updating

```powershell
# make changes locally, run checks
.\.venv\Scripts\python.exe scripts\check_frontend.py
.\.venv\Scripts\python.exe -m pytest
git add <files>
git commit -m "type: concise description"
git push origin main
```

Push to `main` triggers GitHub CI and, when connected, a new Vercel production deployment. Official catalogue/guidance refreshes should follow `docs/MAINTAINING.md`.

## Rollback

- In Vercel: **Deployments → previous working deployment → Promote to Production** for immediate recovery.
- In Git: revert the bad commit or restore the previous seed snapshot and release a patch version. Never rewrite public history.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Function crashes at import | Vercel build/runtime logs; confirm `requirements.txt` installed and `app/main.py` is the detected FastAPI entrypoint |
| `/api/health` 503 | SQLite seed failure; confirm `data/*.json` are included in bundle, `/tmp` writable, then redeploy |
| Old page still appears | hard refresh; confirm Vercel promoted latest production deployment |
| AI unavailable / shows Verified notes | Runtime Logs → look for `AI Gateway returned HTTP ...`. For 403 `customer_verification_required`, add a payment method to the Vercel team. For 402 add credits/raise budget; for 429 retry later. Set `FSH_DISABLE_OLLAMA=1`; verified-notes fallback should respond immediately. |
| Shortlists missing on new domain | browser `localStorage` is per origin; localhost entries do not transfer to `.vercel.app` |
| Data refresh not visible | commit regenerated `data/*.json`, push, verify new deployment health snapshot/checksum |

## Limitations to keep in mind

- Serverless `/tmp` is not durable storage. Do not add accounts, payments or uploaded documents without a real managed database/storage service.
- The free Vercel plan has platform usage limits and cold starts. Fine for an early pilot, not a guarantee of high-volume service.
- Check current Vercel pricing, function limits and Python runtime support in the dashboard; plans change.
- Never put secrets in Git. Use Vercel Project Settings → Environment Variables.
