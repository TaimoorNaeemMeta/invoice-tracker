"""API tests for rules that every endpoint shares (SPEC.md sections 5.2 and 7)."""

import pytest

NOT_LOGGED_IN = {"detail": "not logged in."}
ADMIN_ONLY = {"detail": "admin only."}

# Not JSON at all, and bytes that are not even UTF-8.
BAD_BODIES = [b"{bad", b"\xff"]


def send(client, method, path, content, headers=None):
    headers = {"Content-Type": "application/json", **(headers or {})}
    return client.request(method, path, content=content, headers=headers)


@pytest.mark.parametrize("path", ["/users", "/clients", "/invoices", "/audit"])
@pytest.mark.parametrize("page", [10**17, 10**20])  # the offset, then the page, is past bigint
def test_huge_page_number_gives_an_empty_page(admin, client, path, page):
    response = client.get(f"{path}?page={page}&page_size=100", headers=admin["headers"])
    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.parametrize("content", BAD_BODIES)
def test_malformed_json_without_a_token_gives_401(client, content):
    for method, path in (
        ("POST", "/users"), ("PATCH", "/users/1"),
        ("POST", "/clients"), ("PATCH", "/clients/1"),
        ("POST", "/invoices"), ("PATCH", "/invoices/1"),
    ):
        response = send(client, method, path, content)
        assert response.status_code == 401, (method, path)
        assert response.json() == NOT_LOGGED_IN


@pytest.mark.parametrize("content", BAD_BODIES)
def test_malformed_json_from_staff_gives_403_on_admin_endpoints(staff, client, content):
    for method, path in (("POST", "/users"), ("PATCH", "/users/1")):
        response = send(client, method, path, content, staff["headers"])
        assert response.status_code == 403, (method, path)
        assert response.json() == ADMIN_ONLY


@pytest.mark.parametrize("content", BAD_BODIES)
def test_malformed_json_for_a_missing_id_gives_404(admin, client, content):
    for entity in ("user", "client", "invoice"):
        response = send(client, "PATCH", f"/{entity}s/999", content, admin["headers"])
        assert response.status_code == 404, entity
        assert response.json() == {"detail": f"no {entity} with ID 999."}


@pytest.mark.parametrize("content", BAD_BODIES)
def test_malformed_json_gives_422_once_the_other_checks_pass(admin, client, content):
    for path in ("/clients", "/auth/login"):
        response = send(client, "POST", path, content, admin["headers"])
        assert response.status_code == 422, path
        assert response.json()["detail"][0]["type"] == "json_invalid"


# ---------------------------------------------------------------- NUL characters

NUL_ERROR = {"detail": "text contains characters that can't be used."}

USER = {"email": "new@example.com", "name": "New Person", "role": "staff", "password": "a-good-password"}
CLIENT = {"name": "New Client", "email": "new@example.com"}
INVOICE = {
    "client_id": 1, "amount": "1.00", "issue_date": "2026-12-01",
    "due_date": "2026-12-31", "description": "x", "status": "draft",
}

# Every text field of every body, except passwords (they have their own
# message) and the login (always the same 401).
TEXT_FIELDS = [
    ("users", USER, "email"),
    ("users", USER, "name"),
    ("users", USER, "role"),
    *[("clients", CLIENT, field) for field in CLIENT],
    *[("invoices", INVOICE, field) for field in INVOICE if field != "client_id"],
]


@pytest.mark.parametrize("entity, body, field", TEXT_FIELDS)
def test_nul_in_a_text_field_gives_400(admin, client, make_invoice, entity, body, field):
    make_invoice()  # makes client 1 and invoice 1; the admin is user 1
    bad = body[field] + "\x00"

    responses = [client.post(f"/{entity}", json={**body, field: bad}, headers=admin["headers"])]
    if (entity, field) != ("users", "email"):  # a user's email can't be edited
        responses.append(client.patch(f"/{entity}/1", json={field: bad}, headers=admin["headers"]))

    for response in responses:
        assert response.status_code == 400
        assert response.json() == NUL_ERROR


@pytest.mark.parametrize(
    "path",
    [
        "/clients?q=",
        *[
            f"{path}?{name}="
            for path in ("/invoices", "/invoices/export.csv")
            for name in ("q", "status", "issued_from", "issued_to")
        ],
        "/audit?entity_type=",
        "/audit?action=",
    ],
)
def test_nul_in_a_search_or_filter_gives_400(admin, client, path):
    response = client.get(path + "a%00b", headers=admin["headers"])
    assert response.status_code == 400
    assert response.json() == NUL_ERROR


def test_nul_is_reported_only_after_401_403_and_404(staff, client):
    headers = staff["headers"]
    bad = {"name": "a\x00b"}
    assert client.post("/clients", json=bad).status_code == 401
    assert client.get("/invoices?q=%00").status_code == 401
    assert client.post("/users", json={**USER, **bad}, headers=headers).status_code == 403
    assert client.get("/audit?action=%00", headers=headers).status_code == 403
    assert client.patch("/clients/999", json=bad, headers=headers).status_code == 404
