"""Database helpers: everything that talks to PostgreSQL lives here.

Every function takes the database URL as its first argument (for example
postgresql://invoices:invoices@localhost:5433/invoices), so the tests can use
a separate test database instead of the real one.
Nothing in this file prints anything; it only returns values.
"""

import psycopg
from psycopg.rows import dict_row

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


# ---------------------------------------------------------------- audit

def log_login(database_url, user_id, user_email, ok):
    """Write the audit row for one login attempt (SPEC.md section 6.1).

    user_id is None when nobody has the email that was tried.
    """
    with connect(database_url) as connection:
        connection.execute(
            "INSERT INTO audit_log (user_id, user_email, action, entity_type, entity_id) "
            "VALUES (%s, %s, %s, 'user', %s)",
            (user_id, user_email, "login" if ok else "login_failed", user_id),
        )
