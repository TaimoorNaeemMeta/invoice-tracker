---
name: done-check
description: Read-only check of the project against SPEC.md section 14 ("Done when"). Runs the tests and the frontend build, checks .env is not tracked, looks for leftover placeholder text, and reports a pass/fail table.
disable-model-invocation: true
allowed-tools: Read, Grep, Glob, PowerShell(.\.venv\Scripts\python.exe -m pytest*), Bash(npm run build*), Bash(git status*), Bash(git ls-files*), Bash(docker compose ps*)
---

# Done check

Check the project against **SPEC.md section 14 ("Done when")** and report a pass/fail table.

## Rules

- **Read-only.** Do not create, edit, delete, format or commit any file. Do not run `git add`, `git commit`, `npm install`, `npm audit fix` or any fixer. If something fails, report it; do not fix it.
- The only files written are the build output in `frontend/dist/` (git-ignored) and pytest's cache. That is expected.
- Never print the contents of `.env` or any secret, password or connection string. If test output shows one, leave it out of the report.
- Read SPEC.md section 14 first. Use its bullets, in order, as the rows of the table.

## Steps

Run the commands from the project root. Run steps 1-4 even if an earlier one fails.

1. **Tests:** `.\.venv\Scripts\python.exe -m pytest -q` (run it in PowerShell)
   - Needs `docker compose up -d`. If the database can't be reached, mark tests as FAIL and say so; do not start Docker yourself.
   - Note the passed/failed counts and the names of any failing tests.
2. **Frontend build:** `npm run build` with `frontend` as the working directory (e.g. `npm --prefix frontend run build`).
   - Note any TypeScript or Vite errors (file and line).
3. **`.env` not tracked:**
   - `git status --porcelain --ignored` must not list `.env` as tracked, staged or modified (a `!! .env` ignored line is fine).
   - `git ls-files .env` must print nothing.
4. **Placeholder text:** use Grep on `frontend/src` (case-insensitive) for:
   `Coming on Day`, `Coming soon`, `TODO`, `FIXME`, `placeholder page`, `Not implemented`, `lorem ipsum`.
   - Ignore the HTML `placeholder=` input attribute; it is not placeholder text.
   - List each hit as `file:line`.

## Mapping to section 14

| Section 14 bullet | How to judge it |
|---|---|
| App runs at localhost:5173, expense DB still on 5432 | MANUAL. Not checked automatically. Optionally note `docker compose ps` output (ports only). |
| Admin creates staff; staff can do client/invoice work but cannot delete or open Users/Audit (page and API) | API half: PASS if the users, invoices, clients and auth API tests pass. Page half: MANUAL. |
| Every action is in the audit log with user, action, changed fields; good and bad logins too | PASS if `test_audit.py` and `test_api_audit.py` (and login audit tests in `test_api_auth.py`) pass. |
| Every error in section 7 returns its exact status and `detail` | PASS if all API tests pass. |
| `python -m pytest` passes and never touches `DATABASE_URL` | PASS only if step 1 has zero failures and zero errors. |
| `npm run build` passes. `.env` is not tracked by git | PASS only if step 2 and step 3 both pass. |

Add one extra row: **No placeholder text in frontend/src**, PASS only if step 4 found nothing.

## Report

Print a markdown table with columns: `#`, `Check`, `Result` (PASS / FAIL / MANUAL), `Evidence` (short: counts, failing test names, `file:line`). Then one line with the overall result: **DONE** only if every row is PASS or MANUAL, otherwise **NOT DONE** with the failing rows listed. Keep it short.
