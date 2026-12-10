"""API tests for the clients endpoints: C1-C4 from SPEC.md section 9.3."""

import pytest

import storage


def audit_rows(database_url, entity_type="client"):
    with storage.connect(database_url) as connection:
        return connection.execute(
            "SELECT * FROM audit_log WHERE entity_type = %s ORDER BY id", (entity_type,)
        ).fetchall()


# C1
def test_staff_can_create_get_list_and_patch(staff, client, database_url):
    headers = staff["headers"]

    created = client.post("/clients", json={"name": "  Acme Ltd ", "email": "accounts@acme.example"}, headers=headers)
    assert created.status_code == 201
    acme = created.json()
    assert acme == {
        "id": acme["id"],
        "name": "Acme Ltd",
        "email": "accounts@acme.example",
        "invoice_count": 0,
        "created_at": acme["created_at"],
        "updated_at": acme["updated_at"],
    }
    assert acme["created_at"].endswith("Z")

    got = client.get(f"/clients/{acme['id']}", headers=headers)
    assert got.status_code == 200
    assert got.json() == acme

    listed = client.get("/clients", headers=headers).json()
    assert [c["name"] for c in listed["items"]] == ["Acme Ltd"]

    patched = client.patch(f"/clients/{acme['id']}", json={"email": "billing@acme.example"}, headers=headers)
    assert patched.status_code == 200
    assert patched.json()["email"] == "billing@acme.example"
    assert patched.json()["name"] == "Acme Ltd"

    create_row, update_row = audit_rows(database_url)
    assert (create_row["action"], create_row["user_id"], create_row["entity_id"]) == ("create", staff["user"]["id"], acme["id"])
    assert create_row["details"] == {"name": [None, "Acme Ltd"], "email": [None, "accounts@acme.example"]}
    assert update_row["action"] == "update"
    assert update_row["details"] == {"email": ["accounts@acme.example", "billing@acme.example"]}


def test_email_is_optional(staff, client):
    response = client.post("/clients", json={"name": "Solo"}, headers=staff["headers"])
    assert response.status_code == 201
    assert response.json()["email"] == ""


def test_list_q_matches_name_and_email_ignoring_case(staff, make_client, client):
    make_client("Acme Ltd", "accounts@acme.example")
    make_client("Globex", "PAY@initech.example")
    make_client("Initrode")

    def names(q):
        response = client.get("/clients", params={"q": q}, headers=staff["headers"])
        return [c["name"] for c in response.json()["items"]]

    assert names("acme") == ["Acme Ltd"]
    assert names("INITECH") == ["Globex"]  # matched on email
    assert names("ini") == ["Globex", "Initrode"]  # ordered by name
    assert names("nothing") == []
    assert names("") == ["Acme Ltd", "Globex", "Initrode"]


def test_list_q_escapes_like_wildcards(staff, make_client, client):
    make_client("50% Off Ltd")
    make_client("500 Club")
    make_client("A_B Ltd")
    make_client("AxB Ltd")

    def names(q):
        return [c["name"] for c in client.get("/clients", params={"q": q}, headers=staff["headers"]).json()["items"]]

    assert names("50%") == ["50% Off Ltd"]
    assert names("A_B") == ["A_B Ltd"]


def test_list_paging(staff, make_client, client):
    for n in range(25):
        make_client(f"Client {n:02d}")

    body = client.get("/clients?page_size=10&page=3", headers=staff["headers"]).json()

    assert len(body["items"]) == 5
    assert (body["page"], body["page_size"], body["total"], body["pages"]) == (3, 10, 25, 3)
    assert body["items"][0]["name"] == "Client 20"


def test_list_page_past_the_end_and_out_of_range(staff, client):
    body = client.get("/clients?page=5", headers=staff["headers"]).json()
    assert body == {"items": [], "page": 5, "page_size": 20, "total": 0, "pages": 0}
    assert client.get("/clients?page_size=101", headers=staff["headers"]).status_code == 422


def test_patch_that_changes_nothing_writes_no_row_and_keeps_updated_at(staff, make_client, client, database_url):
    acme = make_client("Acme Ltd", "a@acme.example")
    response = client.patch(f"/clients/{acme['id']}", json={"name": "Acme Ltd"}, headers=staff["headers"])
    assert response.status_code == 200
    assert response.json()["updated_at"] == acme["updated_at"]
    assert [row["action"] for row in audit_rows(database_url)] == ["create"]


@pytest.mark.parametrize("body", [{"name": None}, {"email": None}, {"bogus": 1}, {"invoice_count": 3}])
def test_patch_with_null_or_unknown_field_is_422(staff, make_client, client, body):
    acme = make_client("Acme Ltd")
    assert client.patch(f"/clients/{acme['id']}", json=body, headers=staff["headers"]).status_code == 422


def test_clients_need_a_token(client):
    assert client.get("/clients").status_code == 401
    assert client.post("/clients", json={"name": "X"}).status_code == 401
    assert client.get("/clients/1").status_code == 401
    assert client.patch("/clients/1", json={"name": "X"}).status_code == 401
    assert client.delete("/clients/1").status_code == 401


# C2
def test_duplicate_name_ignoring_case_is_409(staff, make_client, client):
    make_client("Acme Ltd")
    response = client.post("/clients", json={"name": "acme ltd"}, headers=staff["headers"])
    assert response.status_code == 409
    assert response.json() == {"detail": "a client named 'acme ltd' already exists."}


def test_renaming_to_a_taken_name_is_409(staff, make_client, client):
    make_client("Acme Ltd")
    globex = make_client("Globex")
    response = client.patch(f"/clients/{globex['id']}", json={"name": "ACME LTD"}, headers=staff["headers"])
    assert response.status_code == 409
    assert response.json() == {"detail": "a client named 'ACME LTD' already exists."}


@pytest.mark.parametrize("name", ["", "   ", "x" * 201])
def test_bad_name_is_400(staff, client, name):
    response = client.post("/clients", json={"name": name}, headers=staff["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "client name must be 1 to 200 characters."}


def test_200_character_name_is_accepted(staff, client):
    assert client.post("/clients", json={"name": "x" * 200}, headers=staff["headers"]).status_code == 201


@pytest.mark.parametrize("email", ["no-at-sign", "@acme.example", "accounts@", "a@b@c"])
def test_bad_email_is_400(staff, make_client, client, email):
    response = client.post("/clients", json={"name": "Acme Ltd", "email": email}, headers=staff["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "email must look like name@example.com."}

    globex = make_client("Globex")
    response = client.patch(f"/clients/{globex['id']}", json={"email": email}, headers=staff["headers"])
    assert response.status_code == 400


# C3
def test_staff_cannot_delete(staff, make_client, client):
    acme = make_client("Acme Ltd")
    response = client.delete(f"/clients/{acme['id']}", headers=staff["headers"])
    assert response.status_code == 403
    assert response.json() == {"detail": "admin only."}
    assert client.get(f"/clients/{acme['id']}", headers=staff["headers"]).status_code == 200


def test_admin_deletes_unused_client(admin, make_client, client, database_url):
    acme = make_client("Acme Ltd", "a@acme.example")

    response = client.delete(f"/clients/{acme['id']}", headers=admin["headers"])

    assert response.status_code == 200
    assert response.json() == acme
    assert client.get(f"/clients/{acme['id']}", headers=admin["headers"]).status_code == 404
    delete_row = audit_rows(database_url)[-1]
    assert (delete_row["action"], delete_row["entity_id"], delete_row["user_id"]) == ("delete", acme["id"], admin["user"]["id"])
    assert delete_row["details"] == {"name": ["Acme Ltd", None], "email": ["a@acme.example", None]}


def test_admin_cannot_delete_client_with_invoices(admin, make_client, make_invoice, client, database_url):
    acme = make_client("Acme Ltd")
    for status in ("draft", "sent", "paid", "void"):
        make_invoice(client_id=acme["id"], status=status)

    response = client.delete(f"/clients/{acme['id']}", headers=admin["headers"])

    assert response.status_code == 409
    assert response.json() == {"detail": "client 'Acme Ltd' has 4 invoices; delete or reassign them first."}
    still_there = client.get(f"/clients/{acme['id']}", headers=admin["headers"]).json()
    assert still_there["invoice_count"] == 4
    assert [row["action"] for row in audit_rows(database_url)] == ["create"]  # no client delete


# C4
@pytest.mark.parametrize("client_id", [7, 99999999999])
def test_missing_id_is_404(admin, client, client_id):
    message = {"detail": f"no client with ID {client_id}."}
    for response in (
        client.get(f"/clients/{client_id}", headers=admin["headers"]),
        client.patch(f"/clients/{client_id}", json={"name": "X"}, headers=admin["headers"]),
        client.delete(f"/clients/{client_id}", headers=admin["headers"]),
    ):
        assert response.status_code == 404
        assert response.json() == message


def test_staff_deleting_missing_client_gets_403(staff, client):
    assert client.delete("/clients/7", headers=staff["headers"]).status_code == 403
