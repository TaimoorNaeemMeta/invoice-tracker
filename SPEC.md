# Invoice Tracker: Specification (v1)

A small web app for a team to record the invoices it sends to clients. Users log in, and their role controls what they may do. Every change is written to an audit log, and the invoice list can be downloaded as CSV.

**Target:** one developer can build it in **two weeks** (10 working days, section 12).
**Structure:** the same as the expense tracker: flat Python modules, raw SQL with `psycopg`, PostgreSQL in Docker with a separate test database, and a React + Vite + TypeScript page in `frontend/`.
**Language:** Python 3.10 or newer. Node.js LTS for the frontend.

**Python packages (the only ones allowed):** `fastapi`, `uvicorn`, `psycopg[binary]`, `python-dotenv`, `bcrypt` (password hashing), `PyJWT` (login tokens); `pytest` and `httpx2` for tests only (`httpx2` replaces `httpx`, which Starlette's `TestClient` has deprecated; `httpx2` needs Python 3.11 or newer).
**npm packages (the only ones allowed):** `react`, `react-dom`, `react-router-dom`; for building only: `vite`, `@vitejs/plugin-react`, `typescript`, `@types/react`, `@types/react-dom`.

This spec is the source of truth. Error messages, status codes and test cases must match it **character for character**.

---

## 1. Overview

| Thing | Summary |
|---|---|
| **Users** | Log in with email + password. Passwords are stored as bcrypt hashes. A successful login returns a JWT that lasts 8 hours. |
| **Roles** | `admin` and `staff`. Every endpoint checks the role on the server (section 4). The frontend hides buttons too, but that is only for convenience, not security. |
| **Clients** | The companies or people that invoices are sent to. Create, list (with search and paging), edit, delete. |
| **Invoices** | The main record. Create, list (with search, filters and paging), edit, delete, and CSV export. |
| **Audit log** | One row for every create, update or delete, and for every login attempt: who, what, when, and which fields changed. Admin only. |

---

## 2. Data

### 2.1 Money

The rules are the same as in the expense tracker. **Copy `money.py` from the expense tracker**, with `parse_amount` and `format_pence`.

- Amounts are stored as **integer pence**. Parse them with `decimal.Decimal`, never `float`.
- In JSON requests, `amount` is a **string** (`"1200.00"`). A JSON number gives `422`.
- Responses include both `amount_pence` (an integer) and `amount_display` (`"£1,200.00"`).
- An amount must be positive with at most 2 decimals. Otherwise the error is `amount must be a positive number with at most 2 decimals, e.g. 12.50`.

### 2.2 Tables

Tables are created automatically on startup with `CREATE TABLE IF NOT EXISTS` (`storage.init_db`). There is no migrations tool. Every query uses `%s` placeholders, never string formatting.

```sql
CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,          -- stored lowercase, trimmed
    name          TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'staff')),
    password_hash TEXT NOT NULL,                 -- bcrypt hash; never returned by the API
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS clients (
    id         SERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    email      TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS clients_name_lower ON clients (lower(name));

CREATE SEQUENCE IF NOT EXISTS invoice_number_seq;

CREATE TABLE IF NOT EXISTS invoices (
    id           SERIAL PRIMARY KEY,
    number       TEXT NOT NULL UNIQUE,           -- 'INV-0001', assigned by the server
    client_id    INTEGER NOT NULL REFERENCES clients(id),   -- no cascade: see 5.3
    issue_date   DATE NOT NULL,
    due_date     DATE NOT NULL,
    amount_pence INTEGER NOT NULL CHECK (amount_pence > 0),
    description  TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL CHECK (status IN ('draft', 'sent', 'paid', 'void')),
    created_by   INTEGER NOT NULL REFERENCES users(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          SERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_id     INTEGER REFERENCES users(id),    -- NULL only for a failed login
    user_email  TEXT NOT NULL,                   -- copied, so the row reads well on its own
    action      TEXT NOT NULL,                   -- see 6.1
    entity_type TEXT NOT NULL,                   -- 'invoice' | 'client' | 'user'
    entity_id   INTEGER,                         -- no foreign key: the row may be deleted later
    details     JSONB NOT NULL DEFAULT '{}'
);
```

### 2.3 Fields and validation

**Invoice**

| Field | On create | Rules |
|---|---|---|
| number | not sent | The server sets it to `INV-` plus `nextval('invoice_number_seq')`, padded to 4 digits (`INV-0001`; `INV-12345` once past 9999). It can never be edited. A sequence number is not reused after a delete. |
| client_id | required | Must be an existing client. |
| issue_date | optional, default today | `YYYY-MM-DD` |
| due_date | optional, default issue_date + 30 days | `YYYY-MM-DD`, not before issue_date. If it is left out and the default would fall after `9999-12-31`, that is a bad date (section 7). |
| amount | required | section 2.1 |
| description | optional, default `""` | at most 500 characters |
| status | optional, default `draft` | one of `draft`, `sent`, `paid`, `void`; case-insensitive, stored lowercase |

**Status.** Any status can be changed to any other by editing; there are no transition rules. **Overdue is not stored.** An invoice is overdue when `status = 'sent' AND due_date < today` (today means the server's local date). The API returns it as `"is_overdue": true`, and `status=overdue` is accepted as a list filter.

**Client:** `name` is required, 1–200 characters after trimming, and unique ignoring case. `email` is optional. When given, it must contain one `@` with text on both sides (no other email checking).

**User:** `email` is required, unique, and stored lowercase. `name` is required and can't be empty after trimming. `role` is `admin` or `staff`. `password` is 8 to 64 characters and must be something bcrypt can hash (section 3.1).

---

## 3. Authentication

### 3.1 Passwords

- `security.hash_password(plain) -> str` uses `bcrypt.hashpw(plain.encode(), bcrypt.gensalt())`.
- `security.verify_password(plain, hashed) -> bool` uses `bcrypt.checkpw`.
- The plain password is never stored, logged, written to the audit log or returned.

**Password rules.** `validation.check_password(plain)` runs before every hash: in `POST /users`, in `PATCH /users/{id}` and in `create_admin.py`. It checks two things:

1. The password is 8 to 64 characters (`len(plain)`). If not, the error is `password must be 8 to 64 characters.`
2. bcrypt can hash it. bcrypt only takes up to **72 bytes**, and the `bcrypt` package raises `ValueError` for longer input or for a NUL character. 64 characters can be more than 72 bytes once encoded, because characters such as `é` or emoji take 2–4 bytes in UTF-8. So: if `len(plain.encode("utf-8")) > 72` or `"\x00" in plain`, the error is `password contains characters that can't be used; try a different one.`

As a backstop, `hash_password` catches any `ValueError` from bcrypt and raises `ValueError` with that second message, so the API answers **400, never 500**. `verify_password` returns `False` if bcrypt raises `ValueError`. Logging in with a password bcrypt can't handle (for example 1,000 characters) therefore gives the normal `401 incorrect email or password.`, not a 500.

### 3.2 Tokens

- `POST /auth/login` returns a JWT signed with **HS256**, using `JWT_SECRET` from `.env`. Claims: `sub` (the user id as a string), `role`, and `exp` (now + `TOKEN_HOURS`, default 8).
- The client sends it as `Authorization: Bearer <token>`.
- On **every** request, the dependency `current_user` decodes the token and then **reloads the user from the database**. If the user is gone or `is_active` is false, the request gets 401. This means deactivating someone locks them out straight away, and a role change takes effect straight away. The `role` claim is only there for the frontend; the server uses the role from the database.
- There is no logout endpoint. The frontend logs out by throwing the token away.
- If `JWT_SECRET` is missing or shorter than 32 characters, the app refuses to start and shows the message `JWT_SECRET must be set in .env (at least 32 characters).`

### 3.3 The first admin

There is no sign-up. The first admin is created from the command line:

```
python create_admin.py admin@example.com "Ada Admin"
```

It asks for the password twice (with `getpass`), creates an active admin, and prints `Created admin #1 admin@example.com`. If the email already exists, it prints `Error: a user with email admin@example.com already exists.` and exits with code 1. This script writes no audit row.

---

## 4. Permissions

| Action | admin | staff |
|---|---|---|
| Log in, see own profile (`/auth/me`) | ✅ | ✅ |
| List and view clients and invoices, search, export CSV | ✅ | ✅ |
| Create and edit clients and invoices | ✅ | ✅ |
| **Delete** clients | ✅ | ❌ 403 |
| **Delete** invoices (drafts only, see below) | ✅ | ❌ 403 |
| List, create and edit **users** | ✅ | ❌ 403 |
| View the **audit log** | ✅ | ❌ 403 |

Checks are FastAPI dependencies in `security.py`: `current_user` (any logged-in user) and `require_admin` (uses `current_user`, then checks the role). Every endpoint except `POST /auth/login` uses one of them. **A test checks this** (section 9.3, test A6).

**Only draft invoices can be deleted.** Even an admin gets `409 only draft invoices can be deleted; void it instead.` when deleting a `sent`, `paid` or `void` invoice, and nothing is deleted. An invoice that has been sent is kept for the record; to cancel it, set its status to `void`. A client with any non-draft invoice therefore can't be deleted either (its invoices can only be moved to another client).

Safety rule: an admin cannot deactivate themselves or change their own role (`400`, section 7). This makes it impossible to lock the last admin out by accident.

---

## 5. API

The base URL is `http://127.0.0.1:8000`. Every request and response body is JSON, except the CSV export. Timestamps are ISO 8601 in UTC (`"2026-12-08T14:03:11Z"`) and dates are `YYYY-MM-DD`.

### 5.1 Endpoint list

| Method and path | Who | Success |
|---|---|---|
| `POST /auth/login` | anyone | 200 |
| `GET /auth/me` | logged in | 200 |
| `GET /users` | admin | 200 |
| `POST /users` | admin | 201 |
| `PATCH /users/{id}` | admin | 200 |
| `GET /clients` | logged in | 200 |
| `POST /clients` | logged in | 201 |
| `GET /clients/{id}` | logged in | 200 |
| `PATCH /clients/{id}` | logged in | 200 |
| `DELETE /clients/{id}` | admin | 200 |
| `GET /invoices` | logged in | 200 |
| `GET /invoices/export.csv` | logged in | 200 |
| `POST /invoices` | logged in | 201 |
| `GET /invoices/{id}` | logged in | 200 |
| `PATCH /invoices/{id}` | logged in | 200 |
| `DELETE /invoices/{id}` | admin | 200 |
| `GET /audit` | admin | 200 |

Declare `/invoices/export.csv` **before** `/invoices/{id}` in `api.py`. Otherwise FastAPI tries to read `export.csv` as an id.

**Editing uses `PATCH`.** Only the fields you send are changed. Sending `null` for a field, or an unknown field, gives 422. A PATCH that changes nothing still returns 200, but writes **no** audit row and does not change `updated_at`.

**DELETE** returns the deleted object.

### 5.2 Paging (every list endpoint)

The query parameters are `page` (default 1, at least 1) and `page_size` (default 20, from 1 to 100). Values outside those ranges give 422 (use `Query(ge=..., le=...)`). A page past the end returns 200 with `"items": []`.

```json
{ "items": [ ... ], "page": 1, "page_size": 20, "total": 57, "pages": 3 }
```

`pages` is `ceil(total / page_size)`, and `0` when `total` is 0.

### 5.3 Objects

**User** (never includes `password_hash`):
```json
{"id": 2, "email": "sam@example.com", "name": "Sam Staff", "role": "staff", "is_active": true, "created_at": "2026-12-08T09:00:00Z"}
```

**Client:**
```json
{"id": 3, "name": "Acme Ltd", "email": "accounts@acme.example", "invoice_count": 4, "created_at": "...", "updated_at": "..."}
```

**Invoice:**
```json
{
  "id": 12, "number": "INV-0012",
  "client": {"id": 3, "name": "Acme Ltd"},
  "issue_date": "2026-11-01", "due_date": "2026-12-01",
  "amount_pence": 120000, "amount_display": "£1,200.00",
  "description": "November consultancy",
  "status": "sent", "is_overdue": true,
  "created_by": {"id": 2, "name": "Sam Staff"},
  "created_at": "...", "updated_at": "..."
}
```

### 5.4 Endpoints in detail

**`POST /auth/login`.** Body: `{"email": "sam@example.com", "password": "..."}`. The email is matched without regard to case. Success response:
```json
{"access_token": "<jwt>", "token_type": "bearer", "user": { ...user object... }}
```
An unknown email, a wrong password and an inactive user **all** give the same `401 incorrect email or password.` That way the response never reveals which emails exist. Every attempt writes an audit row (section 6).

**`GET /auth/me`** returns the current user object.

**`GET /users`** lists users ordered by `id`, with paging. **`POST /users`** body: `{email, name, role, password}`. **`PATCH /users/{id}`** accepts any of `name`, `role`, `is_active`, `password` (this is how an admin resets a password). The email cannot be changed.

**`GET /clients`**: `q` matches the name or email, case-insensitively, anywhere in the text. Ordered by `name`, with paging. **`POST /clients`** body: `{name, email?}`. **`PATCH /clients/{id}`**: `name`, `email`.
**`DELETE /clients/{id}`**: if the client still has any invoices, the response is `409 client 'Acme Ltd' has 4 invoices; delete or reassign them first.` and nothing is deleted.

**`GET /invoices`**: these filters can all be combined:

| Param | Meaning |
|---|---|
| `q` | Case-insensitive "contains" match on invoice number, client name or description |
| `status` | `draft`, `sent`, `paid`, `void` or `overdue` |
| `client_id` | only this client's invoices |
| `issued_from`, `issued_to` | issue_date range, inclusive (`YYYY-MM-DD`) |

The list is ordered by `issue_date` newest first, then `id` newest first. On top of the paging fields (5.2), the response includes `"total_pence"` and `"total_display"`: the sum over **all** matching invoices, not just the current page. It also includes `"overdue_count"` (an integer): how many of **all** matching invoices are overdue (section 2.3), across all pages, not just the current page. It is `0` when none are.

In `q`, escape `%`, `_` and `\` before using it in `ILIKE` (`ILIKE %s ESCAPE '\'`). Searching for `50%` must only match text that contains "50%".

**`POST /invoices`** body: `{client_id, amount, issue_date?, due_date?, description?, status?}`. **`PATCH /invoices/{id}`**: any of the same fields. The due date rule is checked on the **resulting** pair of dates.

**`GET /invoices/export.csv`** takes the same filters as `GET /invoices` (section 8), but no paging.

**`GET /audit`**: the optional filters `entity_type`, `entity_id`, `user_id` and `action` can be combined. Ordered newest first, with paging. Each item:
```json
{"id": 41, "created_at": "...", "user_id": 2, "user_email": "sam@example.com",
 "action": "update", "entity_type": "invoice", "entity_id": 12,
 "details": {"status": ["draft", "sent"], "amount_pence": [100000, 120000]}}
```

### 5.5 CORS

This works as in the expense tracker. `CORSMiddleware` with `allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"]`, methods `GET, POST, PATCH, DELETE`, and headers `Content-Type, Authorization`. It also sets `expose_headers=["Content-Disposition"]`, so the page can read the CSV file name.

---

## 6. Audit log

### 6.1 What gets written

| Event | action | entity_type / entity_id | user_id, user_email | details |
|---|---|---|---|---|
| create | `create` | the new row | the user who acted | every field: `{"field": [null, new]}` |
| update (something changed) | `update` | the row | the user who acted | **only changed fields**: `{"field": [old, new]}` |
| delete | `delete` | the deleted row | the user who acted | every field: `{"field": [old, null]}` |
| login OK | `login` | `user` / their id | that user | `{}` |
| login failed | `login_failed` | `user` / the id if the email exists, else null | the id or null; `user_email` = the email that was tried | `{}` |

- Fields in `details` use the **database column names** (`amount_pence`, `client_id`, `status`, ...). Dates are written as `YYYY-MM-DD` strings.
- **Passwords:** `password_hash` never appears in the audit log. When a password is set or changed, `details` holds `"password": "changed"`.
- `number`, `created_at`, `updated_at` and `created_by` are left out of `details` for invoices. (`number` is on the row and can be found through `entity_id`.)
- `created_at` and `updated_at` are left out of `details` for clients and users too.

### 6.2 How it is written

- **The data change and its audit row are written in the same database transaction.** Use one `with conn.transaction():` block in `storage.py`. If either fails, neither is saved. Every storage function that changes data takes `actor` (the current user dict) as a parameter.
- The diff is made by one helper, `audit.diff(old: dict, new: dict) -> dict`, which returns only the keys whose values differ. It is a pure function, so it is easy to test.
- The audit log can only be read through the API. There are no endpoints to change or delete audit rows.

---

## 7. Errors

The response body is `{"detail": "<message>"}`. The messages below are exact.

| Situation | Status | detail |
|---|---|---|
| no `Authorization` header | 401 | `not logged in.` |
| token bad, expired, or its user is missing or inactive | 401 | `invalid or expired token.` |
| wrong email or password, or inactive user, at login | 401 | `incorrect email or password.` |
| staff calls an admin-only endpoint | 403 | `admin only.` |
| a NUL character (`\u0000`) in any text field, search or filter, except passwords and the login | 400 | `text contains characters that can't be used.` |
| bad amount | 400 | `amount must be a positive number with at most 2 decimals, e.g. 12.50` |
| bad date | 400 | `date must be YYYY-MM-DD, e.g. 2026-12-08` |
| due before issue | 400 | `due date can't be before the issue date.` |
| unknown status | 400 | `unknown status 'late'. Choose from: draft, sent, paid, void` |
| unknown status in list filter | 400 | `unknown status 'late'. Choose from: draft, sent, paid, void, overdue` |
| invoice body names a missing client | 400 | `no client with ID 9.` |
| description too long | 400 | `description must be at most 500 characters.` |
| client name empty or over 200 | 400 | `client name must be 1 to 200 characters.` |
| client name taken (ignoring case) | 409 | `a client named 'Acme Ltd' already exists.` (the name as typed) |
| bad email (client or user) | 400 | `email must look like name@example.com.` |
| user name empty after trimming | 400 | `user name can't be empty.` |
| user email taken | 409 | `a user with email sam@example.com already exists.` |
| password shorter than 8 or longer than 64 characters | 400 | `password must be 8 to 64 characters.` |
| password bcrypt can't hash (over 72 bytes in UTF-8, or a NUL character) | 400 | `password contains characters that can't be used; try a different one.` |
| unknown role | 400 | `unknown role 'boss'. Choose from: admin, staff` |
| admin changes own role or deactivates self | 400 | `you can't change your own role or deactivate yourself.` |
| client still has invoices | 409 | `client 'Acme Ltd' has 4 invoices; delete or reassign them first.` |
| deleting an invoice that is `sent`, `paid` or `void` | 409 | `only draft invoices can be deleted; void it instead.` |
| id in URL not found | 404 | `no invoice with ID 7.` / `no client with ID 7.` / `no user with ID 7.` |
| wrong body shape, `null` or unknown field in PATCH, amount as a number, paging out of range | 422 | FastAPI's own list (no code needed) |

Passwords and the login have their own answers to a NUL character: a new password gives the bcrypt message above, and a login gives the normal 401.

The order of checks is: **401 → 403 → 404 → 422/400 → 409.** So a staff user deleting a missing invoice gets 403, not 404. The server never answers with a traceback.

401 responses also send the header `WWW-Authenticate: Bearer`.

---

## 8. CSV export

`GET /invoices/export.csv?<same filters as the list>`

- Headers: `Content-Type: text/csv; charset=utf-8` and `Content-Disposition: attachment; filename="invoices-2026-12-08.csv"` (today's date).
- The file is **UTF-8 with a BOM** (`utf-8-sig`), so Excel shows `£` and accented names correctly. Rows end with `\r\n` (the default of Python's `csv` module).
- Built with `csv.writer` into an `io.StringIO`. No streaming is needed at this size.
- It contains every matching row (no paging), in the same order as the list.
- Columns, with this exact header row:

  ```
  Number,Client,Issue date,Due date,Status,Overdue,Amount,Description,Created by
  INV-0012,Acme Ltd,2026-11-01,2026-12-01,sent,yes,1200.00,November consultancy,Sam Staff
  ```
  `Amount` is a plain number with 2 decimals (no `£`, no thousands commas), so spreadsheets read it as a number. `Overdue` is `yes` or `no`.
- **Formula injection guard:** if any text cell starts with `=`, `+`, `-`, `@`, a tab or a carriage return, put a `'` in front of it. Without this, a client named `=HYPERLINK(...)` would run as a formula in Excel.
- With no matching rows, the file contains only the header row.
- Exports are **not** audited. Only data changes and logins are.

---

## 9. Tests

Run them with `python -m pytest`. Tests use `TEST_DATABASE_URL` and never touch `DATABASE_URL` (section 10.3). **Every endpoint in 5.1 has at least one success test and one failure test.** The list below is the required minimum.

### 9.1 Fixtures (`tests/conftest.py`)

- `database_url`: as in the expense tracker. Before each test it runs `TRUNCATE audit_log, invoices, clients, users RESTART IDENTITY CASCADE` and `ALTER SEQUENCE invoice_number_seq RESTART`.
- `client`: a `TestClient(app)` that uses the test database.
- `admin`, `staff`: each creates a user directly through `storage` (no audit row) and logs in. Each returns `{"user": ..., "headers": {"Authorization": "Bearer ..."}}`.
- `make_client(name)` and `make_invoice(**fields)`: helper factories that call the API as admin.
- The tests set `JWT_SECRET` to a fixed 32+ character test value with `monkeypatch`.

### 9.2 Unit tests

- **`test_money.py`** (copied from the expense tracker): `parse_amount` and `format_pence` cases.
- **`test_security.py`**: hash then verify gives True. A wrong password gives False. `hash_password` with 73 bytes raises `ValueError` (not a bcrypt error). `verify_password` with a 1,000-character password returns False without raising. Hashing the same password twice gives different hashes. A token decodes to the right `sub`. An expired token is rejected (make one with `exp` in the past). A token signed with a different secret is rejected.
- **`test_audit.py`**: `diff` returns only changed keys; returns `{}` when nothing changed; handles `None`.

### 9.3 API tests (one file per area)

**`test_api_auth.py`**
- A1 Login OK returns 200, a token and the user without `password_hash`, and writes a `login` audit row.
- A2 A wrong password and an unknown email both return 401 `incorrect email or password.`, each writing a `login_failed` row with the email that was tried.
- A3 An inactive user can't log in (401, the same message). Logging in with a 1,000-character password gives 401 `incorrect email or password.`, not 500.
- A4 `GET /auth/me` with no header returns 401 `not logged in.`; with a garbage token, 401 `invalid or expired token.`; with a valid token, 200.
- A5 A valid token for a user who is then deactivated returns 401 on the next request.
- A6 **Route guard test:** loop over `app.routes`. Calling every route except `POST /auth/login` with no token must give 401. This catches a new endpoint that someone forgot to protect.

**`test_api_users.py`**
- U1 An admin creates a staff user (201, and the password is not in the response). The new user can log in.
- U2 Staff calling `GET /users`, `POST /users` and `PATCH /users/1` get 403 `admin only.`
- U3 A duplicate email gives 409, with the email matched ignoring case. An unknown role gives 400. An empty or blank name gives 400 `user name can't be empty.`, on both `POST /users` and `PATCH /users/{id}`.
- U3b Password length and bcrypt limits, on both `POST /users` and `PATCH /users/{id}`:
  - 7 and 65 characters give 400 `password must be 8 to 64 characters.`
  - 8 and 64 ASCII characters are accepted.
  - 30 emoji (30 characters, 120 bytes) and a password containing `\u0000` give 400 `password contains characters that can't be used; try a different one.`
  - None of these gives 500.
- U4 Admin resets a password with PATCH: the old password stops working and the new one works. The audit details are `{"password": "changed"}`, with no hash.
- U5 An admin who deactivates themselves or changes their own role gets 400.
- U6 PATCH of a missing user returns 404.

**`test_api_clients.py`**
- C1 Create, get, list and patch work for staff. The list `q` matches name and email, and paging fields are right (create 25, `page_size=10`, `page=3` gives 5 items, `pages=3`).
- C2 A duplicate name (`acme ltd` vs `Acme Ltd`) gives 409. An empty name gives 400. A bad email gives 400.
- C3 Staff delete returns 403. Admin delete of an unused client returns 200. Admin delete of a client with invoices returns 409 with the exact message, and the client still exists.
- C4 Get, patch or delete of a missing id returns 404.

**`test_api_invoices.py`**
- I1 Create with only `client_id` and `amount` gives 201, `number` `INV-0001`, status `draft`, today's issue date, due date +30 days, and `created_by` set to the caller.
- I2 The second invoice is `INV-0002`. After an admin deletes #2 (still a `draft`), the next one is `INV-0003`.
- I3 Validation: amount `"abc"` gives 400, amount `12.5` (a number) gives 422, due before issue gives 400, unknown status gives 400, missing client gives 400, a 501-character description gives 400.
- I4 PATCH changes only the fields sent. A PATCH where due < issue (with only `due_date` sent) gives 400. Sending `number` gives 422.
- I5 Overdue: a `sent` invoice due yesterday has `is_overdue: true`. A `paid` invoice due yesterday has `false`. `?status=overdue` returns only the first.
- I6 Search: `q` matches number, client name and description. `q=50%` does not match `500`. `client_id`, `status`, and the `issued_from`/`issued_to` filters (inclusive at both ends) all work, alone and combined.
- I7 Paging, `total_pence` and `overdue_count` cover all matches, not just the page. `overdue_count` follows the filters and is 0 for an empty list. Order is issue_date newest first.
- I8 Staff delete returns 403. Admin delete of a `draft` returns 200 and the deleted invoice, and a get afterwards returns 404. Admin delete of a `sent`, a `paid` and a `void` invoice each return 409 `only draft invoices can be deleted; void it instead.`; each invoice still exists, and no `delete` audit row is written.
- I9 Get, patch or delete of a missing id returns 404. Staff deleting a missing id gets 403 (the order of checks in section 7).

**`test_api_audit.py`**
- L1 Create, then update, then delete an invoice gives three rows, in that order, with the right `action`, `entity_id`, `user_id`, and `details` exactly as in section 6.1.
- L2 A PATCH that changes nothing writes no row.
- L3 Atomicity: monkeypatch the audit insert to raise an error. The invoice create must then fail **and** no invoice must exist.
- L4 Staff gets 403. The filters `entity_type`, `entity_id`, `user_id` and `action` work. Paging works.

**`test_api_export.py`**
- E1 Returns 200 with the `content-type` and the `content-disposition` file name with today's date. The body starts with the BOM and the exact header row.
- E2 The filters are applied (status, q). The file holds all rows, not one page (create 25 rows, and the export has 26 lines).
- E3 Amount is written as `1200.00`. A client named `=cmd` comes out as `'=cmd`.
- E4 With no token, 401. Staff are allowed (200).

**`test_api_cors.py`**: the two CORS tests from the expense tracker, plus a preflight check that `Authorization` is in the allowed headers.

### 9.4 Setup tests

**`test_setup.py`** reads the setup files as text and needs no database.
- D1 `docker-compose.yml` publishes port 5433 on `127.0.0.1` and `[::1]`, and publishes nothing else.
- D2 `docker-compose.yml` requires `POSTGRES_PASSWORD` and has no default for it.
- D3 `.env.example` has a blank `POSTGRES_PASSWORD`, and both URLs hold the placeholder `YOUR_PASSWORD`.

The frontend has no unit tests. `npm run build` must pass with no TypeScript errors.

---

## 10. Files and setup

### 10.1 Layout

```
invoice-tracker/
├── api.py              # FastAPI app, CORS, every endpoint. Returns JSON, never prints.
├── security.py         # hash/verify password, make/read JWT, current_user, require_admin
├── storage.py          # all SQL: init_db, users, clients, invoices, audit inserts and queries
├── audit.py            # diff(old, new); turns rows into audit details
├── exports.py          # invoices -> CSV text (with the formula guard)
├── money.py            # copied from the expense tracker
├── validation.py       # parse_date, parse_status, parse_role, check_email, ... (raise ValueError with section 7 text)
├── create_admin.py     # section 3.3
├── docker-compose.yml  # postgres:17, as in the expense tracker, but published on host port 5433, on this computer only
├── db/init.sql         # CREATE DATABASE invoices_test;
├── .env.example
├── pytest.ini
├── tests/              # section 9
└── frontend/
    ├── package.json, vite.config.ts (port 5173, strictPort), tsconfig.json, index.html
    └── src/
        ├── main.tsx        # router setup
        ├── api.ts          # every fetch call; adds the token; turns 401 into "go to login"
        ├── auth.tsx        # holds the token and current user (React context)
        ├── App.css
        └── pages/
            ├── LoginPage.tsx
            ├── InvoicesPage.tsx     # search, filters, table, paging, Export CSV button
            ├── InvoiceFormPage.tsx  # new + edit share one form
            ├── ClientsPage.tsx      # list, search, paging, inline add/edit
            ├── UsersPage.tsx        # admin only
            └── AuditPage.tsx        # admin only
```

These rules carry over from the expense tracker. Only `api.py` knows about HTTP. `storage.py` functions take the database URL as their first argument. Validation functions raise `ValueError` with the exact text from section 7, and `api.py` turns that into a 400.

### 10.2 `.env.example`

```
POSTGRES_USER=invoices
POSTGRES_PASSWORD=
POSTGRES_DB=invoices
DATABASE_URL=postgresql://invoices:YOUR_PASSWORD@localhost:5433/invoices
TEST_DATABASE_URL=postgresql://invoices:YOUR_PASSWORD@localhost:5433/invoices_test
JWT_SECRET=change-me-to-a-long-random-string-at-least-32-chars
TOKEN_HOURS=8
```

**Port 5433.** The expense tracker's PostgreSQL already uses port 5432 on this machine. This project's `docker-compose.yml` publishes `"127.0.0.1:5433:5432"` and `"[::1]:5433:5432"`: port 5433 on your computer goes to the normal port 5432 inside the container. Both databases can run at the same time. Only the host side changes; inside the container PostgreSQL still listens on 5432.

**This computer only.** Every published port must start with `127.0.0.1:` or `[::1]:`. A plain `"5433:5432"` would let other computers on the network connect to the database. Both addresses are published because `localhost` can mean either one.

**Database password.** `.env.example` leaves `POSTGRES_PASSWORD` blank, because a password in the repository is public. Choose your own (`python -c "import secrets; print(secrets.token_urlsafe(24))"`) and put it in both URLs too, instead of `YOUR_PASSWORD`. If it is missing or blank, `docker compose up` stops with an error that includes `POSTGRES_PASSWORD must be set in .env`. PostgreSQL only reads this value when the volume is first created. To change it later, run `docker compose exec postgres psql -U invoices`, type `\password`, then update `.env`.

`.env` is git-ignored. You can generate a secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

### 10.3 Commands

```
copy .env.example .env                  # then fill in the password and JWT_SECRET (10.2)
docker compose up -d
python -m venv .venv && .venv\Scripts\activate
pip install fastapi uvicorn "psycopg[binary]" python-dotenv bcrypt PyJWT pytest httpx2
python create_admin.py you@example.com "Your Name"
uvicorn api:app --reload                # http://127.0.0.1:8000/docs
cd frontend && npm install && npm run dev   # http://localhost:5173
python -m pytest
```

`conftest.py` refuses to run if `TEST_DATABASE_URL` equals `DATABASE_URL`. If the database can't be reached, it says to run `docker compose up -d`.

---

## 11. Frontend

These rules are the same as in the expense tracker. The page only talks to the API, sends amounts as strings, does no money maths, and shows `amount_display` / `total_display`.

- **Token:** kept in React context and in `sessionStorage`, so a page refresh keeps you logged in and closing the tab logs you out. Every call in `api.ts` adds the `Authorization` header. On any 401, `api.ts` clears the token and sends you to `/login`.
- **Routes:** `/login`, `/invoices`, `/invoices/new`, `/invoices/:id`, `/clients`, `/users`, `/audit`. Every route except `/login` needs a token. `/users` and `/audit` show `Admin only.` to staff. Their nav links and the Delete buttons are hidden for staff. The API still enforces all of this.
- **Invoices page:** a search box (`q`), a status drop-down (including Overdue), a client drop-down, from/to date inputs, a table (Number, Client, Issue, Due, Status with an "Overdue" badge, Amount, Created by), Previous/Next paging with "Page 2 of 3", the filtered total with `N overdue` next to it (`overdue_count` from the API, e.g. `3 overdue`, also shown when it is 0), and an **Export CSV** button. The export button fetches with the token and saves the file through a Blob, because a plain link can't send the token. Filters are kept in the URL query string, so a refresh keeps them.
- **Invoice form:** client drop-down, amount, issue date, due date, description, status. For a new invoice it shows "New invoice". When editing it shows the number. It sends `POST` or `PATCH`, sending only the fields that changed.
- **Errors:** a 400, 404 or 409 shows `detail` in red. A 422 shows `Please check the form.` A network failure shows `Can't reach the API. Is 'uvicorn api:app --reload' running?`
- **Delete** is shown only to admins, and only on `draft` invoices. It asks `Delete INV-0012? This can't be undone.` (`window.confirm`), unlike the expense tracker, because deleted invoices can't be re-created with the same number.

---

## 12. Two-week plan

| Day | Goal |
|---|---|
| 1 | Docker, `.env`, `storage.init_db` with all tables, `conftest.py`, copy `money.py` and its tests |
| 2 | `security.py` (bcrypt, JWT, `current_user`, `require_admin`), `create_admin.py`, `POST /auth/login`, `GET /auth/me`; `test_security`, A1–A5 |
| 3 | `audit.py` and the transactional audit insert; users endpoints; U1–U6, L3 |
| 4 | Clients CRUD with search and paging; C1–C4 |
| 5 | Invoices create, get, patch and the numbering; I1–I4, L1–L2 |
| 6 | Invoice list: filters, overdue, `q` escaping, paging, totals; delete; I5–I9; audit endpoint, L4; route guard test A6 |
| 7 | CSV export, CORS; E1–E4, CORS tests. **The backend is done: every test passes.** |
| 8 | Frontend: Vite setup, `api.ts`, auth context, login page, protected routes |
| 9 | Invoices page (filters, paging, export) and the invoice form |
| 10 | Clients, Users and Audit pages; error messages; try everything as admin and as staff; `npm run build` |

If you fall behind, cut from the frontend first (keep the Clients page simple, make the Audit page a plain table). Never cut tests.

---

## 13. Out of scope

- Invoice line items, VAT or tax, discounts, more than one currency
- PDF invoices, emailing invoices, payment records or partial payments
- Strict status transitions or locking paid invoices
- Self sign-up, "forgot password" emails, refresh tokens, server-side logout, 2FA, rate limiting on login
- Staff only editing their own invoices, or any role besides admin and staff
- Soft delete, undo, or restoring from the audit log
- Auditing reads or exports; CSV export of clients, users or the audit log; CSV import
- Dashboards or charts, deployment, HTTPS, serving the frontend from FastAPI
- ORMs (SQLAlchemy), migration tools (Alembic), UI or state libraries, frontend unit tests

---

## 14. Done when

- `docker compose up -d`, `create_admin.py`, `uvicorn` and `npm run dev` give a working app at `http://localhost:5173`, while the expense tracker's database keeps running on port 5432.
- An admin can create a staff user. That staff user can log in, add a client, add, edit, search and export invoices, and **cannot** delete anything or open Users or Audit (both in the page and when calling the API directly).
- Every action above appears in the audit log with the right user, action and changed fields, and logins (good and bad) appear too.
- Every error in section 7 returns its exact status and `detail`.
- `python -m pytest` passes (every test in section 9, including the route guard test), and never touches `DATABASE_URL`.
- `npm run build` passes. `.env` is not tracked by git.
