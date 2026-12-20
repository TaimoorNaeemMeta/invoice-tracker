"""API tests for login and /auth/me: A1-A5 from SPEC.md section 9.3."""

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import security
import storage

LOGIN_FAILED = {"detail": "incorrect email or password."}


def audit_rows(database_url):
    with storage.connect(database_url) as connection:
        return connection.execute("SELECT * FROM audit_log ORDER BY id").fetchall()


def add_user(database_url, email="sam@example.com", password="correct-horse", role="staff"):
    return storage.create_user(
        database_url, email, "Sam Staff", role, security.hash_password(password)
    )


# A1
def test_login_ok_returns_token_and_user_and_audits(database_url, client):
    user = add_user(database_url)

    # The email is matched without regard to case or spaces.
    response = client.post("/auth/login", json={"email": " SAM@Example.com ", "password": "correct-horse"})

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert security.read_token(body["access_token"]) == user["id"]
    assert body["user"] == {
        "id": user["id"],
        "email": "sam@example.com",
        "name": "Sam Staff",
        "role": "staff",
        "is_active": True,
        "created_at": body["user"]["created_at"],
    }
    assert body["user"]["created_at"].endswith("Z")
    assert "password_hash" not in response.text

    [row] = audit_rows(database_url)
    assert (row["action"], row["entity_type"], row["entity_id"]) == ("login", "user", user["id"])
    assert (row["user_id"], row["user_email"], row["details"]) == (user["id"], "sam@example.com", {})


# A2
def test_wrong_password_and_unknown_email_give_same_401_and_audit(database_url, client):
    user = add_user(database_url)

    wrong = client.post("/auth/login", json={"email": "sam@example.com", "password": "nope-nope"})
    unknown = client.post("/auth/login", json={"email": "Nobody@Example.com", "password": "nope-nope"})

    for response in (wrong, unknown):
        assert response.status_code == 401
        assert response.json() == LOGIN_FAILED
        assert response.headers["www-authenticate"] == "Bearer"

    first, second = audit_rows(database_url)
    assert first["action"] == second["action"] == "login_failed"
    assert (first["user_id"], first["entity_id"], first["user_email"]) == (user["id"], user["id"], "sam@example.com")
    assert (second["user_id"], second["entity_id"], second["user_email"]) == (None, None, "Nobody@Example.com")


# A3
def test_inactive_user_cannot_log_in(database_url, client):
    user = add_user(database_url)
    with storage.connect(database_url) as connection:
        connection.execute("UPDATE users SET is_active = FALSE WHERE id = %s", (user["id"],))

    response = client.post("/auth/login", json={"email": "sam@example.com", "password": "correct-horse"})

    assert response.status_code == 401
    assert response.json() == LOGIN_FAILED
    assert audit_rows(database_url)[-1]["action"] == "login_failed"


def test_1000_character_password_gives_401_not_500(database_url, client):
    add_user(database_url)
    response = client.post("/auth/login", json={"email": "sam@example.com", "password": "x" * 1000})
    assert response.status_code == 401
    assert response.json() == LOGIN_FAILED


def test_nul_character_in_email_gives_401_and_audit(database_url, client):
    # PostgreSQL text can't hold a NUL, so the audit row shows U+FFFD instead.
    response = client.post("/auth/login", json={"email": "a\x00@example.com", "password": "nope-nope"})

    assert response.status_code == 401
    assert response.json() == LOGIN_FAILED
    [row] = audit_rows(database_url)
    assert (row["action"], row["user_id"], row["entity_id"]) == ("login_failed", None, None)
    assert row["user_email"] == "a\ufffd@example.com"


def test_login_with_wrong_body_shape_gives_422(client):
    assert client.post("/auth/login", json={"email": "sam@example.com"}).status_code == 422


# A4
def test_me_without_header_is_not_logged_in(client):
    response = client.get("/auth/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "not logged in."}
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_with_garbage_token_is_invalid(client):
    for header in ("Bearer garbage", "Bearer ", "Basic abc", "garbage"):
        response = client.get("/auth/me", headers={"Authorization": header})
        assert response.status_code == 401, header
        assert response.json() == {"detail": "invalid or expired token."}
        assert response.headers["www-authenticate"] == "Bearer"


def test_me_with_valid_token(staff, client):
    response = client.get("/auth/me", headers=staff["headers"])
    assert response.status_code == 200
    assert response.json()["email"] == "sam@example.com"
    assert "password_hash" not in response.json()


def test_token_for_deleted_user_is_invalid(staff, client, database_url):
    with storage.connect(database_url) as connection:
        connection.execute("DELETE FROM audit_log")
        connection.execute("DELETE FROM users")
    response = client.get("/auth/me", headers=staff["headers"])
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid or expired token."}


# A5
def test_deactivated_user_is_locked_out_at_once(staff, client, database_url):
    assert client.get("/auth/me", headers=staff["headers"]).status_code == 200
    with storage.connect(database_url) as connection:
        connection.execute("UPDATE users SET is_active = FALSE WHERE id = %s", (staff["user"]["id"],))

    response = client.get("/auth/me", headers=staff["headers"])
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid or expired token."}


# require_admin: there are no admin endpoints yet (users come on Day 3), so
# check the dependency on a tiny app made only for this test.
def test_require_admin_blocks_staff_and_lets_admin_in(admin, staff, database_url):
    tiny = FastAPI()

    @tiny.get("/admin-only")
    def admin_only(user: dict = Depends(security.require_admin)):
        return {"id": user["id"]}

    tiny.dependency_overrides[security.get_database_url] = lambda: database_url
    tiny_client = TestClient(tiny)

    blocked = tiny_client.get("/admin-only", headers=staff["headers"])
    assert blocked.status_code == 403
    assert blocked.json() == {"detail": "admin only."}

    allowed = tiny_client.get("/admin-only", headers=admin["headers"])
    assert allowed.status_code == 200
    assert allowed.json() == {"id": admin["user"]["id"]}

    assert tiny_client.get("/admin-only").status_code == 401


# A6: route guard. Every route except POST /auth/login must need a token.
# A new endpoint someone forgot to protect makes this test fail.
def test_every_route_except_login_needs_a_token(client):
    import re

    from fastapi.routing import APIRoute

    from api import app

    checked = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue  # FastAPI's own /docs and /openapi.json pages
        path = re.sub(r"\{[^}]+\}", "1", route.path)
        for method in route.methods:
            if (method, route.path) == ("POST", "/auth/login"):
                continue
            response = client.request(method, path)
            assert response.status_code == 401, f"{method} {route.path} answered {response.status_code}"
            assert response.json() == {"detail": "not logged in."}
            checked.append(f"{method} {route.path}")

    # SPEC.md section 5.1 lists 17 endpoints; all but login are checked.
    assert len(checked) == 16, checked
