# Security review: Invoice Tracker, December 2026

**Standard:** OWASP Top 10 (2025)
**Date:** 2026-12-26
**Code reviewed:** `master` at `d011d5d`
**Scope:** every backend module, the setup files, the CI workflows, the Claude Code hooks and the frontend source. Nothing was changed during the review.

## Summary

There's no SQL injection, no XSS, and every route checks the role on the server. The most serious problem is a configuration trap: the example JWT secret in `.env.example` is accepted as a real one (finding 1). The other findings are medium or low. Many of them come from limits that SPEC.md section 13 sets on purpose (no HTTPS, no rate limiting), and matter mainly once the app is deployed somewhere other than localhost.

| # | Severity | OWASP category | Finding |
|---|---|---|---|
| 1 | High | A04 Cryptographic Failures | The example JWT secret passes the startup check |
| 2 | Medium | A07 Authentication Failures | Resetting a password doesn't end existing sessions |
| 3 | Medium | A07 Authentication Failures | Login has no rate limiting or lockout |
| 4 | Medium | A09 Security Logging & Alerting Failures | Anyone can flood the audit log through the login form |
| 5 | Medium | A03 Software Supply Chain Failures | Dependencies and CI actions aren't pinned |
| 6 | Low | A02 Security Misconfiguration | The app connects to the database as a superuser |
| 7 | Low | A04 Cryptographic Failures | Passwords and tokens travel over plain HTTP |
| 8 | Low | A02 Security Misconfiguration | The token in sessionStorage has no Content Security Policy behind it |
| 9 | Low | A02 Security Misconfiguration | The API docs are public |
| 10 | Low | A10 Mishandling of Exceptional Conditions | Every `ValueError` becomes a 400 that shows its message |
| 11 | Low | A06 Insecure Design | The rule that only drafts can be deleted is easy to get around |
| 12 | Low | A09 Security Logging & Alerting Failures | Security events are logged but nothing alerts anyone |
| 13 | Low | A02 Security Misconfiguration | `TOKEN_HOURS` has no limits |

## Findings, most severe first

### 1. HIGH: The example JWT secret passes the startup check (A04 Cryptographic Failures)

- **Where:** [.env.example:18](../.env.example#L18) and [security.py:58](../security.py#L58)
- **The problem:** The placeholder `change-me-to-a-long-random-string-at-least-32-chars` is 51 characters long. The only check is `len(secret) < 32`, so the app starts happily with it. This file is public on GitHub.
- **How an attacker uses it:** If anyone runs `copy .env.example .env` and forgets to replace the secret, an attacker signs their own token with the public value, `{"sub": "1", "exp": ...}`. User 1 is always the first admin made by `create_admin.py`, so the attacker becomes an admin. They can read and change all data, create more admins, and read the audit log. The server reloads the user from the database on each request, but that doesn't help: user 1 really exists and is active.
- **Fix:** Leave `JWT_SECRET=` blank in `.env.example`, as `POSTGRES_PASSWORD` already is. Also make `get_jwt_secret()` refuse anything containing `change-me`. Add a `test_setup.py` check like D3.

### 2. MEDIUM: Resetting a password doesn't end existing sessions (A07 Authentication Failures)

- **Where:** [api.py:283-284](../api.py#L283-L284) and [security.py:81-87](../security.py#L81-L87)
- **The problem:** A token stays valid until `exp` as long as the user is active. A password change doesn't affect it, and tokens carry no `iat`.
- **How an attacker uses it:** Someone steals a staff password or token. The admin notices and resets the password, which is the obvious response. The attacker's token keeps working for up to 8 more hours. Only deactivating the account locks them out.
- **Fix:** Add a `password_changed_at` column (or a `token_version` counter) to `users`. Put `iat` in the token. In `current_user`, reject any token issued before the last password change.

### 3. MEDIUM: Login has no rate limiting or lockout (A07 Authentication Failures)

- **Where:** [api.py:176](../api.py#L176)
- **The problem:** SPEC.md section 13 deliberately leaves this out of scope, but it is still an OWASP A07 weakness. The password rule is only "at least 8 characters" ([validation.py:153](../validation.py#L153)), with no check against common passwords.
- **How an attacker uses it:** Anyone who can reach port 8000 can try passwords against an email without limit (password spraying or credential stuffing). bcrypt only slows each guess down. Failed attempts are logged, but nothing alerts anyone.
- **Fix:** Slow down or temporarily block attempts per email and per IP address, for example 5 failures, then a growing delay. This needs a small in-memory counter or a table, since the allowed packages include no rate-limit library. Also add a short list of banned common passwords.

### 4. MEDIUM: Anyone can flood the audit log through the login form (A09 Security Logging & Alerting Failures)

- **Where:** [api.py:170-173](../api.py#L170-L173) and [storage.py:567](../storage.py#L567)
- **The problem:** `LoginIn.email` has no length limit. Every failed login stores the email exactly as typed in `audit_log`. The server also has no limit on request body size.
- **How an attacker uses it:** Without any account, an attacker sends thousands of logins, each with an email several megabytes long. This fills the database disk and floods the audit log, burying real entries such as their own password guesses.
- **Fix:** Limit the login email and password lengths in the model, for example `Field(max_length=320)` and `Field(max_length=1024)`. Over-long input should still return the normal 401, so wrap it the way NUL characters are wrapped now. Store only a truncated copy of the tried email in the audit row. Put a body-size limit in front of the app, such as a proxy or middleware.

### 5. MEDIUM: Dependencies and CI actions aren't pinned (A03 Software Supply Chain Failures)

- **Where:**
  - [tests.yml:46](../.github/workflows/tests.yml#L46): `pip install` with no versions
  - [tests.yml:57](../.github/workflows/tests.yml#L57): `npm install` instead of `npm ci`
  - [tests.yml:37](../.github/workflows/tests.yml#L37), [claude.yml:35](../.github/workflows/claude.yml#L35), [claude-code-review.yml:36](../.github/workflows/claude-code-review.yml#L36): actions referenced by movable tags such as `@v7` and `@v1`
  - [frontend/package.json](../frontend/package.json): `^` version ranges
- **How an attacker uses it:** If an upstream package or action tag is compromised, the next CI run pulls the bad version without anyone noticing. In the Claude workflows, that code runs with `CLAUDE_CODE_OAUTH_TOKEN` and `id-token: write`. `npm install` can also quietly rewrite the lockfile instead of failing.
- **Fix:**
  - Add a `requirements.txt` with exact versions, ideally with `--require-hashes`.
  - Use `npm ci` in CI.
  - Pin each action to a full commit SHA, with the version in a comment.
  - Turn on Dependabot to keep the pins up to date.

### 6. LOW: The app connects to the database as a superuser (A02 Security Misconfiguration)

- **Where:** [docker-compose.yml:13](../docker-compose.yml#L13) and [storage.py:84](../storage.py#L84)
- **The problem:** `POSTGRES_USER` is created as a superuser, and the API logs in with that same account.
- **How an attacker uses it:** Today every query uses `%s` placeholders, so there is no SQL injection. But if one is ever added, a superuser can run `COPY ... TO PROGRAM`, which means running commands in the container. It can also rewrite or delete `audit_log`, which SPEC.md section 6.2 says must be impossible.
- **Fix:** Create a separate app role. Give it only `SELECT/INSERT/UPDATE/DELETE` on the data tables, and only `SELECT/INSERT` on `audit_log`. Use the superuser only for `init_db`.

### 7. LOW: Passwords and tokens travel over plain HTTP (A04 Cryptographic Failures)

- **Where:** [frontend/src/api.ts:5](../frontend/src/api.ts#L5)
- **The problem:** The API address is `http://`. SPEC.md section 13 rules out HTTPS, and everything listens on localhost only, which is why this is low.
- **How an attacker uses it:** If the API is ever reachable over a network, anyone on that network can read passwords and bearer tokens.
- **Fix:** Put a TLS reverse proxy in front of any deployment that isn't localhost, and make the API address configurable.

### 8. LOW: The token in sessionStorage has no Content Security Policy behind it (A02 Security Misconfiguration)

- **Where:** [frontend/src/api.ts:30](../frontend/src/api.ts#L30) and [frontend/index.html](../frontend/index.html)
- **The problem:** Storing the token in sessionStorage is what the spec asks for. But nothing stops injected script from running if XSS ever appears.
- **How an attacker uses it:** There is no XSS today: React escapes all output and the code never uses `dangerouslySetInnerHTML`. But a single future XSS bug would let script read the token and send it to the attacker.
- **Fix:** Add a strict CSP, for example `default-src 'self'; connect-src http://127.0.0.1:8000`, plus `X-Content-Type-Options: nosniff` and `frame-ancestors 'none'` when the frontend is served for real.

### 9. LOW: The API docs are public (A02 Security Misconfiguration)

- **Where:** [api.py:88](../api.py#L88)
- **The problem:** `/docs`, `/redoc` and `/openapi.json` need no login. The route-guard test skips them on purpose ([tests/test_api_auth.py:180](../tests/test_api_auth.py#L180)).
- **How an attacker uses it:** Without logging in, anyone gets a full map of every endpoint, parameter and admin action. The Swagger page also loads JavaScript from a CDN.
- **Fix:** Use `FastAPI(docs_url=None, redoc_url=None, openapi_url=None)` outside development, controlled by an environment variable.

### 10. LOW: Every `ValueError` becomes a 400 that shows its message (A10 Mishandling of Exceptional Conditions)

- **Where:** [api.py:102-105](../api.py#L102-L105)
- **The problem:** The handler meant for validation errors catches every `ValueError`, from any code, and returns `str(error)` to the client.
- **How an attacker uses it:** No path leaks anything today. But any future library call that raises `ValueError` with internal details (a value, a path, a parse error) would show that text to the user as a 400, and a real bug would look like bad input.
- **Fix:** Have `validation.py`, `money.py` and `security.py` raise their own `UserInputError(ValueError)` class, and map only that to 400. Let any other exception become a plain 500.

### 11. LOW: The rule that only drafts can be deleted is easy to get around (A06 Insecure Design)

- **Where:** [api.py:561-562](../api.py#L561-L562) and [storage.py:451](../storage.py#L451)
- **The problem:** Any status can be changed to any other (SPEC.md section 2.3 says so on purpose).
- **How an attacker uses it:** An admin, or an admin working with a staff user, changes a `paid` invoice to `draft` and then deletes it. That defeats "kept for the record". Staff can also change the amount of a sent or paid invoice. The audit log keeps the history, but nothing prevents it.
- **Fix:** If records must be kept, refuse changing anything back to `draft`, lock `amount_pence` and `client_id` once an invoice is `sent`, or only allow deleting invoices that have never left draft.

### 12. LOW: Security events are logged but nothing alerts anyone (A09 Security Logging & Alerting Failures)

- **Where:** [security.py:126-130](../security.py#L126-L130)
- **The problem:** 403 refusals and bad or expired tokens aren't logged. Nothing alerts on bursts of `login_failed` rows.
- **How an attacker uses it:** A staff user probing admin endpoints, or someone replaying stolen tokens, leaves no trace. A brute-force attack (finding 3) is recorded, but only shows up if someone happens to read the audit page.
- **Fix:** Send 401 and 403 events to a structured application log, not the audit table. Add a simple alert, for example more than 20 `login_failed` rows for one email within 10 minutes.

### 13. LOW: `TOKEN_HOURS` has no limits (A02 Security Misconfiguration)

- **Where:** [security.py:65](../security.py#L65)
- **The problem:** The value is read with `float()` and never checked.
- **How it goes wrong:** A typo such as `TOKEN_HOURS=8000` quietly gives tokens that last almost a year. A value like `inf` makes every login fail with a 500.
- **Fix:** Check at startup that it is between 0.25 and 24, and refuse to start otherwise, as the JWT_SECRET check does.

## What the project already does well

- **No SQL injection.** Every query uses `%s` placeholders. The one dynamic column name in `list_audit` comes from a fixed list ([storage.py:532](../storage.py#L532)). `ILIKE` search text is escaped correctly ([storage.py:220-227](../storage.py#L220-L227)).
- **Access control on the server.** `current_user` and `require_admin` are on every route. A test fails if anyone adds an unprotected route. The role comes from the database on every request, never from the token. Deactivating someone locks them out at once.
- **Safe check order.** The role check runs before the "not found" check, so staff can't use 404s to discover which records exist.
- **Request bodies are strict.** `extra="forbid"` on every model blocks mass assignment, for example sending `number`, `created_by` or `password_hash`.
- **Password handling.** Passwords are hashed with bcrypt with its own random salt. Both the 72-byte limit and NUL characters are handled. The hash is never returned or written to the audit log.
- **Login is hard to probe.** Unknown email, wrong password and inactive user all get the same 401. A dummy hash makes the timing match too.
- **JWT handling.** The algorithm is fixed to HS256, which blocks `alg: none` and algorithm-switching attacks. `exp` and `sub` are required, and a too-short secret stops startup.
- **Audit integrity.** Each change and its audit row are saved in one transaction, and a test proves it. Only the fields that changed are recorded. There's no API to edit or delete audit rows.
- **CSV formula-injection guard** on every text cell, with a test.
- **Strict input checks.** Amounts use `Decimal`, NaN and Infinity are rejected, and there are caps on integer ranges and paging offsets. NUL characters get a 400 instead of a 500. Malformed or deeply nested JSON is handled. No tracebacks reach the client.
- **CORS is a short allow-list** with no credentials. Tokens are bearer headers, not cookies, so cross-site request forgery doesn't apply.
- **Secrets hygiene.** `.env` is git-ignored. The database port is open on 127.0.0.1 and [::1] only, and the Docker setup has no default password; `test_setup.py` checks both. A Claude Code hook blocks access to `.env`, and the test hook hides database passwords in its output. The CI secret is clearly marked test-only.
- **Small attack surface.** Few dependencies, React escapes all output, and the frontend never uses `dangerouslySetInnerHTML`.
- **Narrow CI permissions.** The workflows only get read access (`contents: read` and similar).

## Decisions

| Finding | Decision |
|---|---|
| 1. Example JWT secret accepted | **Fix in Phase 5** |
| 2. Password reset doesn't end sessions | **Fix in Phase 5** |
| 4. Audit log flooding through login | **Fix in Phase 5** |
| 13. `TOKEN_HOURS` has no limits | **Fix in Phase 5** |
| 3. No login rate limiting | Handle during deployment and monitoring |
| 6. Database superuser | Handle during deployment and monitoring |
| 7. Plain HTTP | Handle during deployment and monitoring |
| 8. No Content Security Policy | Handle during deployment and monitoring |
| 9. Public API docs | Handle during deployment and monitoring |
| 12. No alerting on security events | Handle during deployment and monitoring |
| 5. Unpinned dependencies and actions | Fix in a separate CI pull request |
| 10. Global `ValueError` handler | Accepted for now: a code-quality issue, and nothing leaks today |
| 11. Draft-only delete can be bypassed | Pending a business-rule decision on status transitions |
