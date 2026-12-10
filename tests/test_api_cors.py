"""CORS tests (SPEC.md section 5.5): the Vite page on port 5173 may call
the API; other sites may not."""

import pytest


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_allowed_origin_gets_cors_headers(client, origin):
    response = client.get("/auth/me", headers={"Origin": origin})
    assert response.headers["access-control-allow-origin"] == origin
    # The page must be able to read the CSV file name.
    assert "content-disposition" in response.headers["access-control-expose-headers"].lower()


def test_other_origin_gets_no_cors_headers(client):
    response = client.get("/auth/me", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_preflight_allows_authorization_header_and_patch(client):
    response = client.options(
        "/invoices/1",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers and "content-type" in allowed_headers
    assert "PATCH" in response.headers["access-control-allow-methods"]


def test_preflight_from_other_origin_is_refused(client):
    response = client.options(
        "/invoices",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert response.status_code == 400
