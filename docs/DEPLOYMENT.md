# Deploying Finland Student Hub on Vercel

The app is configured as a Vercel Python serverless function with FastAPI. No separate frontend build is required.

## How the deployment works

- Vercel's **FastAPI** framework preset auto-detects the `FastAPI` instance named `app` in `app/main.py` and runs it as the single function handling all routes.
- `vercel.json` configures that entrypoint (`app/main.py`) to include `data/*.json` in the function bundle. Do **not** add a catch-all rewrite or another framework entrypoint: the fastapi preset takes precedence over files under `api/` and a rewrite to a different path changes the request path FastAPI sees.
- `.python-version` selects Python 3.12 for the Vercel runtime; local development uses 3.13.
- Vercel's deployed bundle is read-only. On first database request in an instance, `ensure_database()` seeds SQLite into the writable `/tmp/finland-student-hub/app.db`.
- Small browser state such as shortlisted programmes stays in the visitor's `localStorage`.
- `chat_cache` is ephemeral on Vercel. Cold starts or different instances do not share it.
- With `FSH_DISABLE_OLLAMA=1`, AI Chat skips the local model call and returns grounded knowledge-base notes. No model API or paid AI service is required.

## Deploy via Vercel dashboard

1. Sign in to Vercel with the GitHub account that owns `Dipen-Rajbanshi/finland-student-hub`.
2. Choose **Add New → Project** and import the GitHub repository.
3. Framework preset: **FastAPI** (auto-detected). Root directory: `./`. Leave build/output settings at their defaults; Vercel detects `app/main.py` and installs `requirements.txt`.
4. Add environment variables:
   - `FSH_DISABLE_OLLAMA` = `1` — recommended for the free pilot; uses grounded fallback.
   - Do not set `OLLAMA_URL` on Vercel unless you later host a reachable model service.
   - `FSH_DATA_DIR` is optional. Without it, Vercel's `VERCEL` environment variable selects `/tmp/finland-student-hub`.
5. Click **Deploy** and wait for the production URL, normally `https://<project>.vercel.app`.

Alternatively, with the Vercel CLI authenticated locally: `npx vercel` for preview and `npx vercel --prod` for production. The dashboard GitHub integration is preferable initially because every push can create a preview deployment.

## First deployment checks

Open these URLs after deployment:

| URL | Expected |
| --- | --- |
| `/api/health` | `status: ok`, `version: 0.2.0`, 36 universities, 931 programmes, grounded-fallback AI mode |
| `/api/meta` | version `0.2.0`, snapshot date `2026-12-26`, 64-character checksum |
| `/` | Modern guide with "What do you need help with?" and no Journey tab |
| `/api/universities` | 36 institutions |
| `/api/programmes?university_id=1` | 20 Haaga-Helia English-taught degree offerings |
| `/api/haaga/pilot` | 4 majors, 91 courses, 144 implementations |

Then test by hand:

1. **Home:** DVV registration and Kela are direct links in the same card; no EU/EEA choice appears before browsing.
2. **Application guidelines:** card opens the full guide; the 2027 deadline cards render inside it; official application/acceptance links open.
3. **Schools:** choose UAS → select Haaga-Helia from the dropdown → Business Information Technology appears → open it → choose a major such as Software Development → courses populate; official links open.
4. **Other institution:** choose a research university such as Aalto → open a degree → generic official programme details dialog works.
5. **Directory:** search and category chips work; Housing card opens the housing category.
6. **AI Chat:** with Ollama disabled, a question returns verified knowledge-base notes and a `fallback-kb` label. No answer is cached permanently.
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
| AI slow or unavailable | set `FSH_DISABLE_OLLAMA=1`; grounded fallback should respond immediately |
| Shortlists missing on new domain | browser `localStorage` is per origin; localhost entries do not transfer to `.vercel.app` |
| Data refresh not visible | commit regenerated `data/*.json`, push, verify new deployment health snapshot/checksum |

## Limitations to keep in mind

- Serverless `/tmp` is not durable storage. Do not add accounts, payments or uploaded documents without a real managed database/storage service.
- The free Vercel plan has platform usage limits and cold starts. Fine for an early pilot, not a guarantee of high-volume service.
- Check current Vercel pricing, function limits and Python runtime support in the dashboard; plans change.
- Never put secrets in Git. Use Vercel Project Settings → Environment Variables.
