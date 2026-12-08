"""Database helpers: everything that talks to PostgreSQL lives here.

Every function takes the database URL as its first argument (for example
postgresql://invoices:invoices@localhost:5433/invoices), so the tests can use
a separate test database instead of the real one.
Nothing in this file prints anything; it only returns values.
"""

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import audit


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
            (page_size, (page - 1) * page_size),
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


# ---------------------------------------------------------------- audit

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

    user_id is None when nobody has the email that was tried.
    """
    with connect(database_url) as connection:
        write_audit(
            connection,
            {"id": user_id, "email": user_email},
            "login" if ok else "login_failed",
            "user",
            user_id,
            {},
        )
