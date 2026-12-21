# Invoice Tracker

A small web app for a team to record the invoices it sends to clients. People log in, and their role (**admin** or **staff**) decides what they may do. Every change and every login attempt is written to an audit log, and the invoice list can be downloaded as a CSV file that opens safely in Excel.

**Stack:** Python · FastAPI · PostgreSQL (raw SQL with `psycopg`, no ORM) · bcrypt + JWT · React · TypeScript · Vite · Docker · pytest (234 tests)

## Features

- **Login with roles.** Passwords are stored as bcrypt hashes, and logging in returns a JWT that lasts 8 hours. The server checks the role on every endpoint; the frontend also hides admin-only buttons, but only for convenience.
- **Clients.** Create, search, page through, edit and delete (admin only). A client that still has invoices can't be deleted.
- **Invoices.** The server gives out numbers (`INV-0001`, never reused after a delete), with sensible defaults: today's date, due in 30 days, status `draft`. Only draft invoices can be deleted; a sent invoice is voided instead, so it stays on record.
- **Search and filters.** Search text, status (including **Overdue**, which is worked out from the due date and never stored), client and a date range, all combinable. A total is shown over every match, not just the current page. The filters live in the URL, so a refresh keeps them.
- **Money done right.** Amounts are stored as whole pence and parsed with `Decimal`, never `float`. The API takes amounts as strings and returns both pence and a display value (`£1,200.00`).
- **Audit log.** One row for every create, update, delete and login attempt, recording who, what, when and which fields changed (`{"status": ["draft", "sent"]}`). Admins can filter it by type, record, user and action.
- **CSV export.** Takes the same filters as the list. It's written as UTF-8 with a BOM, so `£` and accented names show correctly in Excel, and it's protected against formula injection.
- **User management.** Admins create users, change roles, deactivate people (they're locked out at once) and reset passwords.

## How it fits together

```mermaid
flowchart LR
    B["Browser<br/>React + TypeScript<br/>(Vite, port 5173)"]
    A["API<br/>FastAPI<br/>(uvicorn, port 8000)"]
    D[("PostgreSQL 17<br/>in Docker<br/>(port 5433)")]
    B -- "JSON over HTTP<br/>Authorization: Bearer &lt;JWT&gt;" --> A
    A -- "raw SQL, %s placeholders<br/>one transaction per change" --> D
```

The backend is a few flat modules, each with one job:

| File | Job |
|---|---|
| `api.py` | Every endpoint, plus CORS. The only file that knows about HTTP. |
| `security.py` | bcrypt, JWT, and the `current_user` / `require_admin` checks |
| `storage.py` | All SQL; each change and its audit row are saved in one transaction |
| `validation.py`, `money.py` | Input checks with exact error messages; pence ↔ `£1,200.00` |
| `audit.py`, `exports.py` | Audit "what changed" diffs; CSV building with the formula guard |
| `frontend/src/` | `api.ts` (every fetch call), `auth.tsx` (login state), and one file per page |

## Run it

You need Docker, Python 3.11 or newer, and Node.js. The commands below are for Windows; on macOS or Linux, use `cp` instead of `copy` and `source .venv/bin/activate`.

1. **Settings.** Copy the example file, then make two random values: one for the database password, one for `JWT_SECRET` (at least 32 characters). In `.env`, put the password in `POSTGRES_PASSWORD` and in both URLs, instead of `YOUR_PASSWORD`:
   ```
   copy .env.example .env
   python -c "import secrets; print(secrets.token_urlsafe(24))"
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
2. **Database.** This starts PostgreSQL on port 5433, reachable from this computer only, and creates the main and test databases:
   ```
   docker compose up -d
   ```
3. **Python packages:**
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install fastapi uvicorn "psycopg[binary]" python-dotenv bcrypt PyJWT pytest httpx2
   ```
4. **First admin.** There is no sign-up page, so the first admin is created here. It asks for the password twice and never echoes it:
   ```
   python create_admin.py you@example.com "Your Name"
   ```
5. **API.** The tables are created automatically on startup. Interactive API docs are at http://127.0.0.1:8000/docs.
   ```
   uvicorn api:app --reload
   ```
6. **Frontend.** In a second terminal:
   ```
   cd frontend
   npm install
   npm run dev
   ```
   Open http://localhost:5173 and log in.

## Run the tests

```
docker compose up -d
python -m pytest
```

The **234 tests** run against a separate `invoices_test` database, which is emptied before each test. They read `TEST_DATABASE_URL` and refuse to run if it equals `DATABASE_URL`, so the real data is never touched.

| File | What it covers |
|---|---|
| `test_security.py`, `test_money.py`, `test_audit.py` | Unit tests: hashing, tokens (expired, wrong secret), money parsing, audit diffs |
| `test_api_auth.py` | Login, the identical failure message, deactivation, and the **route guard** test |
| `test_api_users.py`, `test_api_clients.py`, `test_api_invoices.py` | Every endpoint: success, validation, 403/404/409, paging, search escaping, numbering |
| `test_api_audit.py` | Exact audit rows for create, update and delete, and **atomicity** (a failed audit insert saves nothing) |
| `test_api_export.py`, `test_api_cors.py` | CSV format, BOM, filters, the formula guard; CORS rules |
| `test_setup.py` | The database port is open to this computer only, and no database password is published |

The frontend has no unit tests. The type check, `npm run build` in `frontend/`, must pass with no TypeScript errors.

## Five design decisions

**1. The role is reloaded from the database on every request.**
The JWT only carries the user's id. On every request, [`current_user`](security.py) loads the user from the database and refuses the request if they're gone or deactivated. So deactivating someone, or changing their role, takes effect on their very next click, not when their 8-hour token runs out. The `role` inside the token exists only so the frontend knows which buttons to show; the server never trusts it. The cost is one small query per request, which is cheap.

**2. Wrong email and wrong password give the same answer.**
An unknown email, a wrong password and a deactivated account all return `401 incorrect email or password.`. If they gave different messages, anyone could find out which emails have accounts. When the email doesn't exist, [the login endpoint](api.py) still checks the password against a dummy bcrypt hash, so the response time gives nothing away either. Every attempt is still audited, with the email that was tried.

**3. A change and its audit row are saved in one transaction.**
Every storage function that changes data writes its audit row with the same database connection, inside one `with connection.transaction():` block (see [`storage.py`](storage.py)). If either insert fails, neither is saved, so the log can never miss a change or record one that didn't happen. A test proves it: it makes the audit insert fail on purpose, then checks that no invoice was created.

**4. A test fails if anyone adds an unprotected endpoint.**
Every endpoint must use a login check, but that is easy to forget on a new one. The [route guard test](tests/test_api_auth.py) loops over every route the app has, calls each one without a token, and expects `401`. The only allowed exception is `POST /auth/login`. A forgotten check fails the build instead of reaching users.

**5. The CSV export defends against formula injection.**
If a client is named `=HYPERLINK("http://evil.example", "Click")`, Excel would run that text as a formula when someone opens the export. [`exports.guard`](exports.py) puts a `'` in front of any text cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return, so Excel shows it as plain text. Amounts are written as plain numbers (`1200.00`, no `£` or commas), so spreadsheets can still sum them.

## Known limitations

This is a deliberately small, two-week project. These are out of scope:

- No invoice line items, VAT or tax, discounts, or more than one currency
- No PDF invoices, no emailing invoices, no payment records or partial payments
- No strict status rules: any status can change to any other, and paid invoices aren't locked
- No self sign-up, "forgot password" emails, refresh tokens, server-side logout, two-factor login, or rate limiting on login
- Staff can edit any invoice, not just their own, and there are only two roles
- Deletes are permanent: no soft delete, undo, or restoring from the audit log
- Reads and exports aren't audited; only invoices can be exported (not clients, users or the audit log), and there's no CSV import
- No dashboards or charts, no deployment or HTTPS setup, and the frontend isn't served by FastAPI
- No ORM or migration tool (tables are created with `CREATE TABLE IF NOT EXISTS`), no UI or state libraries, and no frontend unit tests
