"""Shared test setup. pytest loads this file automatically.

Every test that asks for `database_url` gets the TEST database from
TEST_DATABASE_URL in .env, with its tables created and emptied first, so IDs
and invoice numbers start at 1 again. The real database (DATABASE_URL) is
never touched.
"""

import os
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values

import security
import storage

ENV_FILE = Path(__file__).parent.parent / ".env"


@pytest.fixture
def database_url():
    # dotenv_values only reads the file; it doesn't change os.environ,
    # so the real DATABASE_URL can't sneak into the tests.
    settings = {**dotenv_values(ENV_FILE), **os.environ}
    test_url = settings.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.fail("TEST_DATABASE_URL is not set. Copy .env.example to .env.")
    if test_url == settings.get("DATABASE_URL"):
        pytest.fail("TEST_DATABASE_URL must be different from DATABASE_URL.")

    try:
        storage.init_db(test_url)
        with storage.connect(test_url) as connection:
            connection.execute(
                "TRUNCATE audit_log, invoices, clients, users RESTART IDENTITY CASCADE"
            )
            connection.execute("ALTER SEQUENCE invoice_number_seq RESTART")
    except psycopg.OperationalError as error:
        pytest.fail(f"Can't reach the test database. Run: docker compose up -d\n{error}")

    return test_url


# A fixed secret just for the tests (not the one in .env).
TEST_JWT_SECRET = "test-secret-that-is-at-least-32-characters-long"


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    return TEST_JWT_SECRET


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch):
    """Tests only: hash with 4 rounds instead of the default 12.

    The hashes are still real bcrypt; they are just quick to make and
    check, which keeps the many logged-in tests fast. The app itself
    is not changed.
    """
    real_gensalt = security.bcrypt.gensalt
    monkeypatch.setattr(security.bcrypt, "gensalt", lambda: real_gensalt(rounds=4))


@pytest.fixture
def client(database_url):
    """A test client for the API that uses the TEST database.

    Not used as a with-block, so the app's startup (which reads
    DATABASE_URL) does not run.
    """
    from fastapi.testclient import TestClient

    from api import app

    app.dependency_overrides[security.get_database_url] = lambda: database_url
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_user(database_url, client, role, email, name, password="correct-horse-battery"):
    """Create a user straight in the database (no audit row), then log in."""
    user = storage.create_user(
        database_url, email, name, role, security.hash_password(password)
    )
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {
        "user": user,
        "password": password,
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.fixture
def admin(database_url, client):
    return make_user(database_url, client, "admin", "admin@example.com", "Ada Admin")


@pytest.fixture
def staff(database_url, client):
    return make_user(database_url, client, "staff", "sam@example.com", "Sam Staff")


@pytest.fixture
def make_client(client, admin):
    """make_client("Acme Ltd") creates a client through the API as admin."""

    def make(name, email=""):
        response = client.post("/clients", json={"name": name, "email": email}, headers=admin["headers"])
        assert response.status_code == 201, response.text
        return response.json()

    return make


@pytest.fixture
def make_invoice(client, admin, make_client):
    """make_invoice(amount="12.50", status="sent", ...) creates an invoice
    through the API as admin. Without client_id it uses a client called
    "Acme Ltd", made on first use. amount defaults to "100.00"."""
    default_client = {}

    def make(**fields):
        if "client_id" not in fields:
            if not default_client:
                default_client.update(make_client("Acme Ltd"))
            fields["client_id"] = default_client["id"]
        fields.setdefault("amount", "100.00")
        response = client.post("/invoices", json=fields, headers=admin["headers"])
        assert response.status_code == 201, response.text
        return response.json()

    return make
