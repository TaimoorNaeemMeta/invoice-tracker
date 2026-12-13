# CLAUDE.md

- Read SPEC.md before any task; it is the source of truth, exact messages included.
- Run tests: `.\.venv\Scripts\python.exe -m pytest` (needs: `docker compose up -d`)
- PostgreSQL runs on port 5433.
- Never commit `.env`. Never print, log or commit secrets or passwords.
- Tests use `TEST_DATABASE_URL` only, never `DATABASE_URL`.
- After each change, explain in 2-3 simple sentences what the part does and why, at system level.
