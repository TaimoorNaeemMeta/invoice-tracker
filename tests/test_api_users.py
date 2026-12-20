"""API tests for the users endpoints: U1-U6 from SPEC.md section 9.3."""

import pytest

import storage

ADMIN_ONLY = {"detail": "admin only."}
LENGTH_ERROR = {"detail": "password must be 8 to 64 characters."}
CHARS_ERROR = {"detail": "password contains characters that can't be used; try a different one."}


def new_user_body(**overrides):
    body = {"email": "new@example.com", "name": "New Person", "role": "staff", "password": "a-good-password"}
    body.update(overrides)
    return body


def audit_rows(database_url, action):
    with storage.connect(database_url) as connection:
        return connection.execute(
            "SELECT * FROM audit_log WHERE action = %s ORDER BY id", (action,)
        ).fetchall()


def login(client, email, password):
    return client.post("/auth/login", json={"email": email, "password": password})


# U1
def test_admin_creates_staff_user_who_can_log_in(admin, client, database_url):
    response = client.post("/users", json=new_user_body(email=" New@Example.com "), headers=admin["headers"])

    assert response.status_code == 201
    user = response.json()
    assert user == {
        "id": user["id"],
        "email": "new@example.com",
        "name": "New Person",
        "role": "staff",
        "is_active": True,
        "created_at": user["created_at"],
    }
    assert "a-good-password" not in response.text
    assert "password_hash" not in response.text

    assert login(client, "new@example.com", "a-good-password").status_code == 200

    [row] = audit_rows(database_url, "create")
    assert (row["entity_type"], row["entity_id"]) == ("user", user["id"])
    assert (row["user_id"], row["user_email"]) == (admin["user"]["id"], "admin@example.com")
    assert row["details"] == {
        "email": [None, "new@example.com"],
        "name": [None, "New Person"],
        "role": [None, "staff"],
        "is_active": [None, True],
        "password": "changed",
    }


@pytest.mark.parametrize("name", ["", "   "])
def test_blank_name_gives_400_on_create_and_patch(admin, staff, client, database_url, name):
    message = {"detail": "user name can't be empty."}
    user_url = f"/users/{staff['user']['id']}"

    created = client.post("/users", json=new_user_body(name=name), headers=admin["headers"])
    patched = client.patch(user_url, json={"name": name}, headers=admin["headers"])

    for response in (created, patched):
        assert response.status_code == 400
        assert response.json() == message
    assert storage.get_user_by_email(database_url, "new@example.com") is None
    assert storage.get_user(database_url, staff["user"]["id"])["name"] == "Sam Staff"


def test_list_users_ordered_by_id_with_paging(admin, staff, client):
    for n in range(3):
        client.post("/users", json=new_user_body(email=f"u{n}@example.com"), headers=admin["headers"])

    response = client.get("/users?page=2&page_size=2", headers=admin["headers"])

    assert response.status_code == 200
    body = response.json()
    assert (body["page"], body["page_size"], body["total"], body["pages"]) == (2, 2, 5, 3)
    assert [user["email"] for user in body["items"]] == ["u0@example.com", "u1@example.com"]
    assert all("password_hash" not in user for user in body["items"])


@pytest.mark.parametrize("query", ["page=0", "page_size=0", "page_size=101"])
def test_list_users_paging_out_of_range_is_422(admin, client, query):
    assert client.get(f"/users?{query}", headers=admin["headers"]).status_code == 422


def test_list_users_page_past_the_end_is_empty(admin, client):
    body = client.get("/users?page=9", headers=admin["headers"]).json()
    assert body["items"] == [] and body["total"] == 1


# U2
def test_staff_gets_403_on_every_users_endpoint(staff, client):
    calls = [
        client.get("/users", headers=staff["headers"]),
        client.post("/users", json=new_user_body(), headers=staff["headers"]),
        client.patch("/users/1", json={"name": "X"}, headers=staff["headers"]),
        # 403 comes before 404 and 422 (section 7).
        client.patch("/users/999", json={"bogus": 1}, headers=staff["headers"]),
    ]
    for response in calls:
        assert response.status_code == 403
        assert response.json() == ADMIN_ONLY


def test_users_endpoints_need_a_token(client):
    assert client.get("/users").status_code == 401
    assert client.post("/users", json=new_user_body()).status_code == 401
    assert client.patch("/users/1", json={"name": "X"}).status_code == 401


# U3
def test_duplicate_email_ignoring_case_is_409(admin, client):
    response = client.post("/users", json=new_user_body(email="ADMIN@example.com"), headers=admin["headers"])
    assert response.status_code == 409
    assert response.json() == {"detail": "a user with email admin@example.com already exists."}


def test_unknown_role_is_400(admin, client):
    response = client.post("/users", json=new_user_body(role="boss"), headers=admin["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "unknown role 'boss'. Choose from: admin, staff"}

    response = client.patch("/users/1", json={"role": "boss"}, headers=admin["headers"])
    assert response.status_code == 400


def test_bad_email_is_400(admin, client):
    response = client.post("/users", json=new_user_body(email="not-an-email"), headers=admin["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "email must look like name@example.com."}


def test_role_is_case_insensitive(admin, client):
    response = client.post("/users", json=new_user_body(role="Admin"), headers=admin["headers"])
    assert response.status_code == 201
    assert response.json()["role"] == "admin"


# U3b
BAD_PASSWORDS = [
    ("a" * 7, LENGTH_ERROR),
    ("a" * 65, LENGTH_ERROR),
    ("\U0001F600" * 30, CHARS_ERROR),  # 30 characters, 120 bytes
    ("abc\u0000defgh", CHARS_ERROR),
]


@pytest.mark.parametrize("password, error", BAD_PASSWORDS)
def test_bad_password_on_create_is_400(admin, client, password, error):
    response = client.post("/users", json=new_user_body(password=password), headers=admin["headers"])
    assert response.status_code == 400
    assert response.json() == error


@pytest.mark.parametrize("password, error", BAD_PASSWORDS)
def test_bad_password_on_patch_is_400(admin, staff, client, password, error):
    response = client.patch(f"/users/{staff['user']['id']}", json={"password": password}, headers=admin["headers"])
    assert response.status_code == 400
    assert response.json() == error


@pytest.mark.parametrize("password", ["a" * 8, "a" * 64])
def test_8_and_64_ascii_characters_are_accepted(admin, staff, client, password):
    created = client.post("/users", json=new_user_body(password=password), headers=admin["headers"])
    assert created.status_code == 201
    assert login(client, "new@example.com", password).status_code == 200

    patched = client.patch(f"/users/{staff['user']['id']}", json={"password": password}, headers=admin["headers"])
    assert patched.status_code == 200
    assert login(client, "sam@example.com", password).status_code == 200


# U4
def test_admin_resets_password(admin, staff, client, database_url):
    response = client.patch(
        f"/users/{staff['user']['id']}", json={"password": "a-brand-new-one"}, headers=admin["headers"]
    )

    assert response.status_code == 200
    assert "password_hash" not in response.text
    assert login(client, "sam@example.com", staff["password"]).status_code == 401
    assert login(client, "sam@example.com", "a-brand-new-one").status_code == 200

    [row] = audit_rows(database_url, "update")
    assert row["details"] == {"password": "changed"}
    assert (row["entity_id"], row["user_id"]) == (staff["user"]["id"], admin["user"]["id"])


def test_patch_changes_only_sent_fields_and_audits_the_diff(admin, staff, client, database_url):
    response = client.patch(
        f"/users/{staff['user']['id']}",
        json={"name": "Samantha", "role": "ADMIN", "is_active": True},
        headers=admin["headers"],
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Samantha"
    assert response.json()["role"] == "admin"
    assert response.json()["email"] == "sam@example.com"
    [row] = audit_rows(database_url, "update")
    assert row["details"] == {"name": ["Sam Staff", "Samantha"], "role": ["staff", "admin"]}


def test_patch_that_changes_nothing_writes_no_audit_row(admin, staff, client, database_url):
    response = client.patch(
        f"/users/{staff['user']['id']}", json={"name": "Sam Staff", "role": "staff"}, headers=admin["headers"]
    )
    assert response.status_code == 200
    assert audit_rows(database_url, "update") == []


def test_deactivating_a_user_locks_them_out(admin, staff, client):
    response = client.patch(f"/users/{staff['user']['id']}", json={"is_active": False}, headers=admin["headers"])
    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert client.get("/auth/me", headers=staff["headers"]).status_code == 401


@pytest.mark.parametrize("body", [{"name": None}, {"email": "x@example.com"}, {"bogus": 1}, {"is_active": None}])
def test_patch_with_null_or_unknown_field_is_422(admin, staff, client, body):
    response = client.patch(f"/users/{staff['user']['id']}", json=body, headers=admin["headers"])
    assert response.status_code == 422


# U5
@pytest.mark.parametrize("body", [{"role": "staff"}, {"is_active": False}])
def test_admin_cannot_change_own_role_or_deactivate_self(admin, client, body):
    response = client.patch(f"/users/{admin['user']['id']}", json=body, headers=admin["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "you can't change your own role or deactivate yourself."}
    assert client.get("/auth/me", headers=admin["headers"]).json()["role"] == "admin"


def test_admin_can_rename_self(admin, client):
    response = client.patch(
        f"/users/{admin['user']['id']}", json={"name": "Ada A.", "role": "admin"}, headers=admin["headers"]
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Ada A."


# U6
@pytest.mark.parametrize("user_id", [999, 99999999999])
def test_patch_missing_user_is_404(admin, client, user_id):
    response = client.patch(f"/users/{user_id}", json={"name": "X"}, headers=admin["headers"])
    assert response.status_code == 404
    assert response.json() == {"detail": f"no user with ID {user_id}."}


def test_missing_user_404_comes_before_422(admin, client):
    response = client.patch("/users/999", json={"bogus": 1}, headers=admin["headers"])
    assert response.status_code == 404
