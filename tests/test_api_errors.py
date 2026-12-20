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
