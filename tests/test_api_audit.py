"""Audit log tests from SPEC.md section 9.3.

Day 3 has L3 (atomicity) for users, the only data that can be changed so
far. Day 5 adds the invoice version of L3 plus L1 and L2; Day 6 adds L4.
"""

from fastapi.testclient import TestClient

import storage
from api import app


def broken_audit(*args, **kwargs):
    raise RuntimeError("audit insert failed")


def count(database_url, sql, params=()):
    with storage.connect(database_url) as connection:
        return connection.execute(sql, params).fetchone()["n"]


# L3
def test_user_create_fails_and_saves_nothing_when_audit_insert_fails(
    admin, client, database_url, monkeypatch
):
    monkeypatch.setattr(storage, "write_audit", broken_audit)
    # Answer 500 instead of re-raising the error inside the test.
    safe_client = TestClient(app, raise_server_exceptions=False)

    response = safe_client.post(
        "/users",
        json={"email": "new@example.com", "name": "New", "role": "staff", "password": "a-good-password"},
        headers=admin["headers"],
    )

    assert response.status_code == 500
    assert "audit insert failed" not in response.text  # no traceback leaks out
    assert count(database_url, "SELECT count(*) AS n FROM users WHERE email = %s", ("new@example.com",)) == 0


def test_user_update_fails_and_changes_nothing_when_audit_insert_fails(
    admin, staff, client, database_url, monkeypatch
):
    monkeypatch.setattr(storage, "write_audit", broken_audit)
    safe_client = TestClient(app, raise_server_exceptions=False)

    response = safe_client.patch(
        f"/users/{staff['user']['id']}", json={"name": "Changed"}, headers=admin["headers"]
    )

    assert response.status_code == 500
    assert storage.get_user(database_url, staff["user"]["id"])["name"] == "Sam Staff"
