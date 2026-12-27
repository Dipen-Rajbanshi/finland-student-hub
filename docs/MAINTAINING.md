# Maintainer and release runbook

This is the practical tutor guide for changing, versioning, releasing and rolling back Finland Student Hub. Run every command from the project root in PowerShell unless stated otherwise.

## 1. Mental model

There are two things to version:

1. **Application code and documentation** – `app/`, `scripts/`, `tests/`, `README.md`, etc.
2. **Official information snapshots** – primarily `data/seed_content.json` and its manifest `data/catalogue_meta.json`.

`data/app.db` is generated from the seed file and is intentionally ignored by Git. To rebuild it at any time:

```powershell
.\.venv\Scripts\python.exe scripts\seed_db.py
```

That means a code checkout plus the seed file is enough to reproduce the application. Never hand-edit the production database as a way to publish content; make changes in structured files, commit them and rebuild/deploy.

## 2. Check the state before doing anything

```powershell
git status --short
git branch --show-current
git log --oneline -5
git tag -l
```

The working tree should be clean. If `git status` shows unexpected changes, understand them before switching branches or tagging.

## 3. Day-to-day Git workflow

For every feature, fix or content refresh:

```powershell
git switch main
git pull --ff-only                 # once a remote exists
git switch -c feat/short-description
```

Make focused changes, run checks, then commit:

```powershell
.\.venv\Scripts\python.exe scripts\check_frontend.py
.\.venv\Scripts\python.exe -m pytest
git add path\to\changed\files
git commit -m "feat(schools): add degree-level filter"
git switch main
git merge --ff-only feat/short-description
git branch -d feat/short-description
git push origin main               # once a remote exists
```

For a solo project a fast-forward merge into `main` is enough; pull-request review becomes useful when someone else joins or when an AI agent is making larger changes.

### Commit message convention

| Prefix | Use for |
| --- | --- |
| `feat:` | A new user-facing feature |
| `fix:` | A bug fix |
| `data:` | Official catalogue or guidance content refresh |
| `docs:` | Documentation only |
| `test:` | Tests only |
| `chore:` | Tooling, dependencies, maintenance |
| `refactor:` | Internal restructuring without behaviour change |

Write the reason in the commit body when it is not obvious. Small, logical commits are easier to review and revert than one giant commit.

## 4. When to increase the version

The current version lives in `app/__init__.py` as `__version__`. Semantic versioning uses `MAJOR.MINOR.PATCH`.

| Change | Version step | Example |
| --- | --- | --- |
| Bug fix, wording correction, routine data refresh | Patch: `0.1.0 → 0.1.1` | Fix a wrong programme link |
| New backwards-compatible feature | Minor: `0.1.1 → 0.2.0` | Journey v2 or application plan |
| Breaking API/schema or major redesign | Major: `0.x → 1.0.0` or `1.x → 2.0.0` | Remove/rename public API fields |

Before `1.0.0`, minor versions may still evolve quickly; keep the changelog honest about what changed.

## 5. Release procedure

Use this for every release after `v0.1.0`:

1. Start from an up-to-date `main` with a clean working tree.
2. Decide the next version, for example `0.2.0`.
3. Update `__version__` in `app/__init__.py`.
4. Move items in `CHANGELOG.md` from `[Unreleased]` into a dated section such as `## [0.2.0] - 2027-01-15`.
5. Run all checks:

   ```powershell
   .\.venv\Scripts\python.exe scripts\check_frontend.py
   .\.venv\Scripts\python.exe -m pytest
   ```

6. Commit the release preparation:

   ```powershell
   git add app/__init__.py CHANGELOG.md
   git commit -m "chore(release): prepare v0.2.0"
   ```

7. Create an annotated tag on the tested commit:

   ```powershell
   git tag -a v0.2.0 -m "v0.2.0 - Journey v2 application plan"
   ```

8. Push the branch and the tag:

   ```powershell
   git push origin main
   git push origin v0.2.0
   ```

The `Release` GitHub Actions workflow runs on every `v*` tag: it re-runs checks and creates a GitHub Release using the annotated tag and generated notes. The `CI` workflow runs on pushes to `main`, pull requests and tags.

Validate what a tag points to:

```powershell
git show --stat v0.2.0
```

Never move or force-push a published tag. If a release is wrong, publish a new patch release.

## 6. Connecting your private remote the first time

This repository currently has **no remote configured**. Create an empty **private** repository on GitHub or GitLab, then connect it. For a GitHub repository named `finland-student-hub` under your account:

```powershell
git remote add origin https://github.com/YOUR-USERNAME/finland-student-hub.git
git push -u origin main
git push origin v0.1.0
```

If you later install and authenticate the GitHub CLI (`gh auth login`), you can create the private repository and push in one step:

```powershell
gh repo create finland-student-hub --private --source . --remote origin --push
git push origin v0.1.0
```

Before pushing, confirm no secrets are tracked:

```powershell
git ls-files | Select-String -Pattern "\.env|secret|key|token|\.db$"
```

Only `.gitignore` or harmless names should appear. `.env`, `.venv`, `data/app.db`, backups and machine-specific runtime hooks are already ignored.

## 7. Official information refresh workflow

Use this when refreshing the programme/university catalogue:

```powershell
git switch main
git switch -c data/refresh-YYYY-MM
.\.venv\Scripts\python.exe scripts\fetch_study_catalogue.py
.\.venv\Scripts\python.exe scripts\seed_db.py
.\.venv\Scripts\python.exe scripts\check_frontend.py
.\.venv\Scripts\python.exe -m pytest
```

The refresh script:

- fetches English-taught degree records from the official Studyinfo/Opintopolku API;
- updates only `universities` and `programmes` in `data/seed_content.json`;
- writes `data/catalogue_meta.json` with snapshot date, counts, source and checksum.

It does not update checklist items, deadlines, services, knowledge-base notes or curated statutory guidance.

### Review checklist before committing data

- Check the console summary and `data/catalogue_meta.json`.
- Confirm unexpected count changes are genuinely official changes, not API drift or a failed fetch.
- Spot-check a few institutions and programmes in the running app.
- If counts changed, update any count assertions in tests and the changelog deliberately.
- Commit data and code separately where practical:

  ```powershell
  git add data/seed_content.json data/catalogue_meta.json
  git commit -m "data: refresh official Studyinfo catalogue for January 2027"
  ```

- Release as a patch by default, or minor if the refresh adds important new features/coverage.

### How often?

- **Programme catalogue:** monthly and immediately before an application round.
- **Deadlines and admissions guidance:** before every intake and whenever an authority announces a change. These are more sensitive than descriptive programme text.
- **Dependencies:** review Dependabot pull requests monthly; run the full suite before merging.

## 8. How to handle corrections and rollbacks

### Bad code release

Preferred fix on shared history:

```powershell
git switch main
git switch -c fix/release-issue
git revert <bad-commit-sha>          # creates a new revert commit; history is preserved
# run tests
git tag -a v0.2.1 -m "v0.2.1 - rollback bad change"
git push origin main
git push origin v0.2.1
```

If deploying from tags, redeploying the previous known-good tag is also valid for immediate recovery. Never rewrite public history or move an existing tag.

### Bad data refresh

Since `app.db` is generated, restore the previous seed snapshot in Git, rebuild and release a patch:

```powershell
git revert <bad-data-commit-sha>
.\.venv\Scripts\python.exe scripts\seed_db.py
.\.venv\Scripts\python.exe -m pytest
git tag -a v0.2.2 -m "v0.2.2 - restore verified catalogue snapshot"
git push origin main
git push origin v0.2.2
```

Keep local backups under `data/backups/` (ignored by Git) before risky migrations. Backups are recovery aids, not the release mechanism.

### Wrong admissions information

Treat this as urgent: correct the structured source record, document the official source and date, rebuild, test, and publish a patch release. If the incorrect information could mislead applicants about a deadline or eligibility, state the correction clearly in the changelog/release notes.

## 9. What changes when you later add accounts or hosted AI

Right now browser progress is local and the server database is reproducible content. Once real user data is stored on the server:

- add explicit schema migrations instead of rebuilding tables;
- schedule and test encrypted database backups and restore drills;
- document retention and privacy/GDPR obligations;
- store production secrets only in the hosting platform/GitHub Secrets;
- use staging before production for migrations.

For a public hosted AI chat, remember that the current cache stores submitted questions. Either make that storage ephemeral, document retention, or remove question retention before launch.

## 10. Quick reference

| Task | Command |
| --- | --- |
| Frontend static check | `.\.venv\Scripts\python.exe scripts\check_frontend.py` |
| Full tests | `.\.venv\Scripts\python.exe -m pytest` |
| Rebuild local DB | `.\.venv\Scripts\python.exe scripts\seed_db.py` |
| Refresh official catalogue | `.\.venv\Scripts\python.exe scripts\fetch_study_catalogue.py` |
| Run locally | `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload` |
| Inspect release | `git show --stat v0.1.0` |
| List releases | `git tag -n` |
| Verify version/catalogue | open `http://127.0.0.1:8000/api/meta` |
