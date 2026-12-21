"""Database helpers: everything that talks to PostgreSQL lives here.

Every function takes the database URL as its first argument (for example
postgresql://invoices:YOUR_PASSWORD@localhost:5433/invoices), so the tests can use
a separate test database instead of the real one.
Nothing in this file prints anything; it only returns values.
"""

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import audit
import validation


class Conflict(Exception):
    """The change clashes with data that is already there (api.py: 409)."""

# The tables from SPEC.md section 2.2. "IF NOT EXISTS" makes it safe to run
# this again on a database that already has them.
CREATE_TABLES = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id            SERIAL PRIMARY KEY,
        email         TEXT NOT NULL UNIQUE,
        name          TEXT NOT NULL,
        role          TEXT NOT NULL CHECK (role IN ('admin', 'staff')),
        password_hash TEXT NOT NULL,
        is_active     BOOLEAN NOT NULL DEFAULT TRUE,
        created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS clients (
        id         SERIAL PRIMARY KEY,
        name       TEXT NOT NULL,
        email      TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    # Client names are unique ignoring case: "Acme Ltd" and "acme ltd" clash.
    "CREATE UNIQUE INDEX IF NOT EXISTS clients_name_lower ON clients (lower(name))",
    # Gives out invoice numbers 1, 2, 3, ... (never reused after a delete).
    "CREATE SEQUENCE IF NOT EXISTS invoice_number_seq",
    """
    CREATE TABLE IF NOT EXISTS invoices (
        id           SERIAL PRIMARY KEY,
        number       TEXT NOT NULL UNIQUE,
        client_id    INTEGER NOT NULL REFERENCES clients(id),
        issue_date   DATE NOT NULL,
        due_date     DATE NOT NULL,
        amount_pence INTEGER NOT NULL CHECK (amount_pence > 0),
        description  TEXT NOT NULL DEFAULT '',
        status       TEXT NOT NULL CHECK (status IN ('draft', 'sent', 'paid', 'void')),
        created_by   INTEGER NOT NULL REFERENCES users(id),
        created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_log (
        id          SERIAL PRIMARY KEY,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        user_id     INTEGER REFERENCES users(id),
        user_email  TEXT NOT NULL,
        action      TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_id   INTEGER,
        details     JSONB NOT NULL DEFAULT '{}'
    )
    """,
]


def connect(database_url):
    """Open a connection to the database.

    Rows come back as dicts ({"id": 1, "email": ...}) instead of tuples.
    Use it as "with connect(url) as connection:". When the with-block ends,
    the changes are saved (committed) and the connection is closed.
    """
    return psycopg.connect(database_url, row_factory=dict_row)


def init_db(database_url):
    """Create every table, index and sequence that doesn't exist yet.

    All of it happens in one transaction: either everything is created,
    or nothing is.
    """
    with connect(database_url) as connection:
        for sql in CREATE_TABLES:
            connection.execute(sql)


# ---------------------------------------------------------------- users

USER_COLUMNS = "id, email, name, role, password_hash, is_active, created_at"

# The largest SERIAL id. Asking PostgreSQL for a bigger one is an error, not
# "no such row", so look-ups check this first and answer None.
MAX_ID = 2**31 - 1


# The largest OFFSET PostgreSQL takes (a bigint).
MAX_OFFSET = 2**63 - 1


def page_offset(page, page_size):
    """How many rows to skip. Capped, so a huge page number is just a page
    past the end (empty) and not a database error."""
    return min((page - 1) * page_size, MAX_OFFSET)


def create_user(database_url, email, name, role, password_hash):
    """Insert a user and return it as a dict. Writes NO audit row.

    Only create_admin.py and the test fixtures use this. The email must
    already be trimmed and lowercase. A taken email raises
    psycopg.errors.UniqueViolation; the caller turns that into a message.
    """
    with connect(database_url) as connection:
        return connection.execute(
            f"INSERT INTO users (email, name, role, password_hash) "
            f"VALUES (%s, %s, %s, %s) RETURNING {USER_COLUMNS}",
            (email, name, role, password_hash),
        ).fetchone()


def get_user(database_url, user_id):
    """Return the user with this id as a dict, or None."""
    if not 1 <= user_id <= MAX_ID:
        return None
    with connect(database_url) as connection:
        return connection.execute(
            f"SELECT {USER_COLUMNS} FROM users WHERE id = %s", (user_id,)
        ).fetchone()


def get_user_by_email(database_url, email):
    """Return the user with this email (ignoring case), or None."""
    if "\x00" in email:  # PostgreSQL text can't hold a NUL, so nobody has it
        return None
    with connect(database_url) as connection:
        return connection.execute(
            f"SELECT {USER_COLUMNS} FROM users WHERE email = lower(%s)",
            (email.strip(),),
        ).fetchone()


def list_users(database_url, page, page_size):
    """Return (users on this page ordered by id, total number of users)."""
    with connect(database_url) as connection:
        total = connection.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
        users = connection.execute(
            f"SELECT {USER_COLUMNS} FROM users ORDER BY id LIMIT %s OFFSET %s",
            (page_size, page_offset(page, page_size)),
        ).fetchall()
    return users, total


def add_user(database_url, actor, email, name, role, password_hash):
    """Create a user and its "create" audit row in one transaction.

    actor is the admin doing it. Raises Conflict if the email is taken.
    """
    with connect(database_url) as connection, connection.transaction():
        try:
            user = connection.execute(
                f"INSERT INTO users (email, name, role, password_hash) "
                f"VALUES (%s, %s, %s, %s) RETURNING {USER_COLUMNS}",
                (email, name, role, password_hash),
            ).fetchone()
        except psycopg.errors.UniqueViolation:
            raise Conflict(f"a user with email {email} already exists.")

        details = audit.created(audit.user_fields(user))
        details["password"] = "changed"
        write_audit(connection, actor, "create", "user", user["id"], details)
        return user


def update_user(database_url, actor, user_id, changes, password_hash=None):
    """Change a user's name, role and/or is_active, and maybe the password.

    changes holds only the fields that were sent. The update and its audit
    row are saved together, or not at all. If nothing really changes, no
    row is written. Returns the user afterwards, or None if there is no
    such user.
    """
    with connect(database_url) as connection, connection.transaction():
        # FOR UPDATE: nobody else can change this user until we are done.
        old = connection.execute(
            f"SELECT {USER_COLUMNS} FROM users WHERE id = %s FOR UPDATE", (user_id,)
        ).fetchone()
        if old is None:
            return None

        new = {**old, **changes}
        details = audit.diff(audit.user_fields(old), audit.user_fields(new))
        if password_hash is not None:
            new["password_hash"] = password_hash
            details["password"] = "changed"
        if not details:
            return old

        user = connection.execute(
            f"UPDATE users SET name = %s, role = %s, is_active = %s, password_hash = %s "
            f"WHERE id = %s RETURNING {USER_COLUMNS}",
            (new["name"], new["role"], new["is_active"], new["password_hash"], user_id),
        ).fetchone()
        write_audit(connection, actor, "update", "user", user_id, details)
        return user


# ---------------------------------------------------------------- search

def like_pattern(text):
    """Turn search text into an ILIKE "contains" pattern.

    %, _ and \\ are escaped first, so searching for "50%" only matches text
    that really contains "50%". Use it with: ILIKE %s ESCAPE '\\'
    """
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# ---------------------------------------------------------------- clients

CLIENT_SELECT = """
    SELECT c.id, c.name, c.email, c.created_at, c.updated_at,
           (SELECT count(*) FROM invoices i WHERE i.client_id = c.id)::int AS invoice_count
    FROM clients c
"""


def _client(connection, client_id):
    return connection.execute(CLIENT_SELECT + " WHERE c.id = %s", (client_id,)).fetchone()


def _lock_client(connection, client_id):
    """Lock the client row until the transaction ends; False if it's gone."""
    row = connection.execute(
        "SELECT id FROM clients WHERE id = %s FOR UPDATE", (client_id,)
    ).fetchone()
    return row is not None


def _name_taken(name):
    return Conflict(f"a client named '{name}' already exists.")


def get_client(database_url, client_id):
    """Return the client (with invoice_count), or None."""
    if not 1 <= client_id <= MAX_ID:
        return None
    with connect(database_url) as connection:
        return _client(connection, client_id)


def list_clients(database_url, q, page, page_size):
    """Return (clients on this page ordered by name, total matching).

    q matches the name or email, ignoring case, anywhere in the text.
    """
    where, params = "", []
    if q:
        where = " WHERE c.name ILIKE %s ESCAPE '\\' OR c.email ILIKE %s ESCAPE '\\'"
        params = [like_pattern(q)] * 2
    with connect(database_url) as connection:
        total = connection.execute(
            "SELECT count(*) AS n FROM clients c" + where, params
        ).fetchone()["n"]
        clients = connection.execute(
            CLIENT_SELECT + where + " ORDER BY lower(c.name), c.id LIMIT %s OFFSET %s",
            [*params, page_size, page_offset(page, page_size)],
        ).fetchall()
    return clients, total


def add_client(database_url, actor, name, email):
    """Create a client and its audit row together. Conflict if the name is taken."""
    with connect(database_url) as connection, connection.transaction():
        try:
            client_id = connection.execute(
                "INSERT INTO clients (name, email) VALUES (%s, %s) RETURNING id",
                (name, email),
            ).fetchone()["id"]
        except psycopg.errors.UniqueViolation:
            raise _name_taken(name)
        client = _client(connection, client_id)
        write_audit(
            connection, actor, "create", "client", client_id,
            audit.created(audit.client_fields(client)),
        )
        return client


def update_client(database_url, actor, client_id, changes):
    """Change name and/or email. No change means no audit row and the same
    updated_at. Returns the client afterwards, or None if it doesn't exist."""
    with connect(database_url) as connection, connection.transaction():
        if not _lock_client(connection, client_id):
            return None
        old = _client(connection, client_id)
        new = {**old, **changes}
        details = audit.diff(audit.client_fields(old), audit.client_fields(new))
        if not details:
            return old
        try:
            connection.execute(
                "UPDATE clients SET name = %s, email = %s, updated_at = now() WHERE id = %s",
                (new["name"], new["email"], client_id),
            )
        except psycopg.errors.UniqueViolation:
            raise _name_taken(new["name"])
        write_audit(connection, actor, "update", "client", client_id, details)
        return _client(connection, client_id)


def delete_client(database_url, actor, client_id):
    """Delete a client that has no invoices, with its audit row.

    Returns the deleted client, None if it doesn't exist, or raises
    Conflict if it still has invoices.
    """
    with connect(database_url) as connection, connection.transaction():
        # The lock stops anyone adding an invoice to this client meanwhile.
        if not _lock_client(connection, client_id):
            return None
        client = _client(connection, client_id)
        if client["invoice_count"] > 0:
            raise Conflict(
                f"client '{client['name']}' has {client['invoice_count']} invoices; "
                "delete or reassign them first."
            )
        connection.execute("DELETE FROM clients WHERE id = %s", (client_id,))
        write_audit(
            connection, actor, "delete", "client", client_id,
            audit.deleted(audit.client_fields(client)),
        )
        return client


# ---------------------------------------------------------------- invoices

INVOICE_SELECT = """
    SELECT i.id, i.number, i.client_id, c.name AS client_name,
           i.issue_date, i.due_date, i.amount_pence, i.description, i.status,
           i.created_by, u.name AS created_by_name, i.created_at, i.updated_at
    FROM invoices i
    JOIN clients c ON c.id = i.client_id
    JOIN users u ON u.id = i.created_by
"""

NOT_DRAFT = "only draft invoices can be deleted; void it instead."


def _invoice(connection, invoice_id):
    return connection.execute(INVOICE_SELECT + " WHERE i.id = %s", (invoice_id,)).fetchone()


def _lock_invoice(connection, invoice_id):
    row = connection.execute(
        "SELECT id FROM invoices WHERE id = %s FOR UPDATE", (invoice_id,)
    ).fetchone()
    return row is not None


def _require_client(connection, client_id):
    """Raise ValueError (a 400) unless the client exists.

    FOR KEY SHARE stops the client being deleted before we commit.
    """
    row = None
    if 1 <= client_id <= MAX_ID:
        row = connection.execute(
            "SELECT id FROM clients WHERE id = %s FOR KEY SHARE", (client_id,)
        ).fetchone()
    if row is None:
        raise ValueError(f"no client with ID {client_id}.")


def get_invoice(database_url, invoice_id):
    """Return the invoice (with client and creator names), or None."""
    if not 1 <= invoice_id <= MAX_ID:
        return None
    with connect(database_url) as connection:
        return _invoice(connection, invoice_id)


def add_invoice(database_url, actor, client_id, issue_date, due_date, amount_pence, description, status):
    """Create an invoice with the next number (INV-0001, ...) and its audit row.

    The values must already be checked. A missing client raises ValueError.
    A number used by a failed or deleted invoice is never given out again.
    """
    with connect(database_url) as connection, connection.transaction():
        _require_client(connection, client_id)
        sequence = connection.execute("SELECT nextval('invoice_number_seq') AS n").fetchone()["n"]
        invoice_id = connection.execute(
            "INSERT INTO invoices (number, client_id, issue_date, due_date, amount_pence, "
            "description, status, created_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (f"INV-{sequence:04d}", client_id, issue_date, due_date, amount_pence,
             description, status, actor["id"]),
        ).fetchone()["id"]
        invoice = _invoice(connection, invoice_id)
        write_audit(
            connection, actor, "create", "invoice", invoice_id,
            audit.created(audit.invoice_fields(invoice)),
        )
        return invoice


def update_invoice(database_url, actor, invoice_id, changes):
    """Apply the sent fields. The due date rule is checked on the resulting
    pair of dates. No real change means no audit row and the same updated_at.
    Returns the invoice afterwards, or None if it doesn't exist."""
    with connect(database_url) as connection, connection.transaction():
        if not _lock_invoice(connection, invoice_id):
            return None
        old = _invoice(connection, invoice_id)
        new = {**old, **changes}
        validation.check_due_date(new["issue_date"], new["due_date"])
        details = audit.diff(audit.invoice_fields(old), audit.invoice_fields(new))
        if not details:
            return old
        if "client_id" in details:
            _require_client(connection, new["client_id"])
        connection.execute(
            "UPDATE invoices SET client_id = %s, issue_date = %s, due_date = %s, amount_pence = %s, "
            "description = %s, status = %s, updated_at = now() WHERE id = %s",
            (new["client_id"], new["issue_date"], new["due_date"], new["amount_pence"],
             new["description"], new["status"], invoice_id),
        )
        write_audit(connection, actor, "update", "invoice", invoice_id, details)
        return _invoice(connection, invoice_id)


def delete_invoice(database_url, actor, invoice_id):
    """Delete a draft invoice with its audit row and return it.

    None if it doesn't exist; Conflict if it isn't a draft (nothing deleted).
    """
    with connect(database_url) as connection, connection.transaction():
        if not _lock_invoice(connection, invoice_id):
            return None
        invoice = _invoice(connection, invoice_id)
        if invoice["status"] != "draft":
            raise Conflict(NOT_DRAFT)
        connection.execute("DELETE FROM invoices WHERE id = %s", (invoice_id,))
        write_audit(
            connection, actor, "delete", "invoice", invoice_id,
            audit.deleted(audit.invoice_fields(invoice)),
        )
        return invoice


def _invoice_where(filters, today):
    """Build the WHERE part of the invoice list from the filters.

    filters may hold q, status (incl. "overdue"), client_id, issued_from and
    issued_to; missing or None means "don't filter". today decides overdue.
    """
    clauses, params = [], []
    if filters.get("q"):
        clauses.append(
            "(i.number ILIKE %s ESCAPE '\\' OR c.name ILIKE %s ESCAPE '\\' "
            "OR i.description ILIKE %s ESCAPE '\\')"
        )
        params += [like_pattern(filters["q"])] * 3
    status = filters.get("status")
    if status == "overdue":
        clauses.append("i.status = 'sent' AND i.due_date < %s")
        params.append(today)
    elif status:
        clauses.append("i.status = %s")
        params.append(status)
    if filters.get("client_id") is not None:
        clauses.append("i.client_id = %s")
        params.append(filters["client_id"])
    if filters.get("issued_from"):
        clauses.append("i.issue_date >= %s")
        params.append(filters["issued_from"])
    if filters.get("issued_to"):
        clauses.append("i.issue_date <= %s")
        params.append(filters["issued_to"])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return where, params


def list_invoices(database_url, filters, today, page=None, page_size=None):
    """Return (invoices, total matching, sum of pence, overdue count).

    The last three cover ALL matches, not just the page.

    Ordered by issue date newest first, then id newest first. Without a
    page, every matching invoice is returned (the CSV export uses that).
    """
    where, params = _invoice_where(filters, today)
    from_part = " FROM invoices i JOIN clients c ON c.id = i.client_id"
    order = " ORDER BY i.issue_date DESC, i.id DESC"
    limit, limit_params = "", []
    if page is not None:
        limit, limit_params = " LIMIT %s OFFSET %s", [page_size, page_offset(page, page_size)]
    with connect(database_url) as connection:
        totals = connection.execute(
            "SELECT count(*) AS n, COALESCE(sum(i.amount_pence), 0)::bigint AS pence,"
            " count(*) FILTER (WHERE i.status = 'sent' AND i.due_date < %s) AS overdue"
            + from_part + where,
            [today, *params],
        ).fetchone()
        rows = connection.execute(
            INVOICE_SELECT + where + order + limit, [*params, *limit_params]
        ).fetchall()
    return rows, totals["n"], totals["pence"], totals["overdue"]


# ---------------------------------------------------------------- audit

AUDIT_FILTERS = ("entity_type", "entity_id", "user_id", "action")


def list_audit(database_url, filters, page, page_size):
    """Return (audit rows newest first, total matching). filters may hold
    entity_type, entity_id, user_id and action; None means "don't filter"."""
    clauses, params = [], []
    for name in AUDIT_FILTERS:
        if filters.get(name) is not None:
            clauses.append(f"{name} = %s")  # name is from the fixed list above
            params.append(filters[name])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connect(database_url) as connection:
        total = connection.execute(
            "SELECT count(*) AS n FROM audit_log" + where, params
        ).fetchone()["n"]
        rows = connection.execute(
            "SELECT * FROM audit_log" + where
            + " ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
            [*params, page_size, page_offset(page, page_size)],
        ).fetchall()
    return rows, total


def write_audit(connection, actor, action, entity_type, entity_id, details):
    """Insert one audit row using the caller's connection.

    The caller runs it inside the same transaction as the data change, so
    the change and its audit row are saved together or not at all.
    actor is a dict with "id" (may be None) and "email".
    """
    connection.execute(
        "INSERT INTO audit_log (user_id, user_email, action, entity_type, entity_id, details) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (actor["id"], actor["email"], action, entity_type, entity_id, Jsonb(details)),
    )


def log_login(database_url, user_id, user_email, ok):
    """Write the audit row for one login attempt (SPEC.md section 6.1).

    user_id is None when nobody has the email that was tried. PostgreSQL text
    can't hold a NUL character, so one is saved as U+FFFD, the usual stand-in.
    """
    user_email = user_email.replace("\x00", "\ufffd")
    with connect(database_url) as connection:
        write_audit(
            connection,
            {"id": user_id, "email": user_email},
            "login" if ok else "login_failed",
            "user",
            user_id,
            {},
        )
