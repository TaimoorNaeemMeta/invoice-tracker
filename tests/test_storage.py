"""Day 1 checks: the database fixture and init_db work."""

import pytest

import storage


def test_init_db_creates_tables_and_sequence(database_url):
    with storage.connect(database_url) as connection:
        tables = {
            row["table_name"]
            for row in connection.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            )
        }
        sequence = connection.execute(
            "SELECT 1 FROM pg_class WHERE relkind = 'S' AND relname = 'invoice_number_seq'"
        ).fetchone()

    assert {"users", "clients", "invoices", "audit_log"} <= tables
    assert sequence is not None


def test_init_db_can_run_twice(database_url):
    storage.init_db(database_url)
    storage.init_db(database_url)


# Runs twice. Each run leaves a user and used-up invoice numbers behind, so
# the second run only passes if the fixture really empties the database.
@pytest.mark.parametrize("run", [1, 2])
def test_fixture_starts_empty_with_numbers_from_1(database_url, run):
    with storage.connect(database_url) as connection:
        users = connection.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
        number = connection.execute("SELECT nextval('invoice_number_seq') AS n").fetchone()["n"]
        user_id = connection.execute(
            "INSERT INTO users (email, name, role, password_hash) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            ("a@example.com", "A", "staff", "not-a-real-hash"),
        ).fetchone()["id"]
        connection.execute("SELECT nextval('invoice_number_seq')")

    assert users == 0
    assert number == 1
    assert user_id == 1
