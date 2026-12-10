"""Audit log tests: L1-L4 from SPEC.md section 9.3.

L3 (atomicity) is checked for invoices, as the spec says, and also for
users, whose create and update go through the same transaction pattern.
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


def invoice_rows(client, admin):
    """The invoice audit rows from GET /audit, oldest first."""
    response = client.get("/audit?entity_type=invoice", headers=admin["headers"])
    assert response.status_code == 200
    return list(reversed(response.json()["items"]))


# L1
def test_create_update_delete_gives_three_rows_in_order(admin, staff, make_client, client):
    acme = make_client("Acme Ltd")
    created = client.post(
        "/invoices",
        json={"client_id": acme["id"], "amount": "1000.00", "issue_date": "2026-11-01",
              "description": "November consultancy"},
        headers=staff["headers"],
    ).json()
    client.patch(
        f"/invoices/{created['id']}", json={"amount": "1200.00", "description": "Nov work"},
        headers=staff["headers"],
    )
    client.delete(f"/invoices/{created['id']}", headers=admin["headers"])

    create, update, delete = invoice_rows(client, admin)

    for row in (create, update, delete):
        assert row["entity_type"] == "invoice"
        assert row["entity_id"] == created["id"]
        assert row["created_at"].endswith("Z")
    assert (create["action"], create["user_id"], create["user_email"]) == ("create", staff["user"]["id"], "sam@example.com")
    assert create["details"] == {
        "client_id": [None, acme["id"]],
        "issue_date": [None, "2026-11-01"],
        "due_date": [None, "2026-12-01"],
        "amount_pence": [None, 100000],
        "description": [None, "November consultancy"],
        "status": [None, "draft"],
    }
    assert (update["action"], update["user_id"]) == ("update", staff["user"]["id"])
    assert update["details"] == {
        "amount_pence": [100000, 120000],
        "description": ["November consultancy", "Nov work"],
    }
    assert (delete["action"], delete["user_id"], delete["user_email"]) == ("delete", admin["user"]["id"], "admin@example.com")
    assert delete["details"] == {
        "client_id": [acme["id"], None],
        "issue_date": ["2026-11-01", None],
        "due_date": ["2026-12-01", None],
        "amount_pence": [120000, None],
        "description": ["Nov work", None],
        "status": ["draft", None],
    }


# L2
def test_patch_that_changes_nothing_writes_no_row(admin, make_invoice, client):
    invoice = make_invoice(amount="50.00", description="Same")
    response = client.patch(
        f"/invoices/{invoice['id']}", json={"amount": "50", "description": "Same"}, headers=admin["headers"]
    )
    assert response.status_code == 200
    assert [row["action"] for row in invoice_rows(client, admin)] == ["create"]


# L3
def test_invoice_create_fails_and_saves_nothing_when_audit_insert_fails(
    admin, make_client, client, database_url, monkeypatch
):
    acme = make_client("Acme Ltd")
    monkeypatch.setattr(storage, "write_audit", broken_audit)
    safe_client = TestClient(app, raise_server_exceptions=False)

    response = safe_client.post("/invoices", json={"client_id": acme["id"], "amount": "10.00"}, headers=admin["headers"])

    assert response.status_code == 500
    assert "audit insert failed" not in response.text
    assert count(database_url, "SELECT count(*) AS n FROM invoices") == 0


# L4
def test_staff_cannot_read_the_audit_log(staff, client):
    response = client.get("/audit", headers=staff["headers"])
    assert response.status_code == 403
    assert response.json() == {"detail": "admin only."}


def test_audit_filters_and_paging(admin, staff, make_client, make_invoice, client):
    acme = make_client("Acme Ltd")  # create client (admin)
    first = make_invoice(client_id=acme["id"])  # create invoice (admin)
    make_invoice(client_id=acme["id"])  # create invoice (admin)
    client.patch(f"/invoices/{first['id']}", json={"status": "sent"}, headers=staff["headers"])  # update (staff)

    def get(**params):
        response = client.get("/audit", params=params, headers=admin["headers"])
        assert response.status_code == 200
        return response.json()

    everything = get()
    # admin login + staff login (fixtures), then the four changes above; newest first.
    assert [row["action"] for row in everything["items"]] == ["update", "create", "create", "create", "login", "login"]
    assert everything["total"] == 6

    assert [r["entity_type"] for r in get(entity_type="client")["items"]] == ["client"]
    assert [r["action"] for r in get(entity_type="invoice", entity_id=first["id"])["items"]] == ["update", "create"]
    assert [r["action"] for r in get(user_id=staff["user"]["id"])["items"]] == ["update", "login"]
    assert [r["entity_id"] for r in get(action="login")["items"]] == [staff["user"]["id"], admin["user"]["id"]]
    assert [r["action"] for r in get(action="create", user_id=admin["user"]["id"], entity_type="invoice")["items"]] == ["create", "create"]
    assert get(action="nothing")["items"] == []

    page = get(page=2, page_size=4)
    assert (page["page"], page["page_size"], page["total"], page["pages"]) == (2, 4, 6, 2)
    assert [row["action"] for row in page["items"]] == ["login", "login"]
    assert client.get("/audit?page_size=101", headers=admin["headers"]).status_code == 422
