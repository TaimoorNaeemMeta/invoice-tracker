"""API tests for invoices: I1-I9 from SPEC.md section 9.3."""

from datetime import date, timedelta

import pytest

import storage

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)
NOT_DRAFT = {"detail": "only draft invoices can be deleted; void it instead."}


def iso(day):
    return day.isoformat()


def numbers(response):
    assert response.status_code == 200, response.text
    return [invoice["number"] for invoice in response.json()["items"]]


def audit_actions(database_url):
    with storage.connect(database_url) as connection:
        rows = connection.execute(
            "SELECT action FROM audit_log WHERE entity_type = 'invoice' ORDER BY id"
        ).fetchall()
    return [row["action"] for row in rows]


# I1
def test_create_with_only_client_and_amount_uses_defaults(staff, make_client, client):
    acme = make_client("Acme Ltd")

    response = client.post("/invoices", json={"client_id": acme["id"], "amount": "1200.00"}, headers=staff["headers"])

    assert response.status_code == 201
    invoice = response.json()
    assert invoice == {
        "id": invoice["id"],
        "number": "INV-0001",
        "client": {"id": acme["id"], "name": "Acme Ltd"},
        "issue_date": iso(TODAY),
        "due_date": iso(TODAY + timedelta(days=30)),
        "amount_pence": 120000,
        "amount_display": "£1,200.00",
        "description": "",
        "status": "draft",
        "is_overdue": False,
        "created_by": {"id": staff["user"]["id"], "name": "Sam Staff"},
        "created_at": invoice["created_at"],
        "updated_at": invoice["updated_at"],
    }
    assert invoice["created_at"].endswith("Z")


def test_create_with_every_field(make_client, staff, client):
    acme = make_client("Acme Ltd")
    body = {
        "client_id": acme["id"], "amount": "12.5", "issue_date": "2026-11-01",
        "due_date": "2026-11-01", "description": "November consultancy", "status": " SENT ",
    }
    invoice = client.post("/invoices", json=body, headers=staff["headers"]).json()
    assert (invoice["issue_date"], invoice["due_date"]) == ("2026-11-01", "2026-11-01")
    assert (invoice["amount_pence"], invoice["status"]) == (1250, "sent")
    assert invoice["description"] == "November consultancy"


def test_due_date_defaults_to_issue_date_plus_30(make_invoice):
    assert make_invoice(issue_date="2026-01-15")["due_date"] == "2026-02-14"


def test_invoice_get_works_for_staff(staff, make_invoice, client):
    invoice = make_invoice()
    response = client.get(f"/invoices/{invoice['id']}", headers=staff["headers"])
    assert response.status_code == 200
    assert response.json() == invoice


# I2
def test_numbers_count_up_and_are_never_reused(admin, make_invoice, client):
    assert make_invoice()["number"] == "INV-0001"
    second = make_invoice()
    assert second["number"] == "INV-0002"

    assert client.delete(f"/invoices/{second['id']}", headers=admin["headers"]).status_code == 200

    assert make_invoice()["number"] == "INV-0003"


# I3
@pytest.mark.parametrize("change, status, detail", [
    ({"amount": "abc"}, 400, "amount must be a positive number with at most 2 decimals, e.g. 12.50"),
    ({"amount": "0"}, 400, "amount must be a positive number with at most 2 decimals, e.g. 12.50"),
    ({"amount": "1.234"}, 400, "amount must be a positive number with at most 2 decimals, e.g. 12.50"),
    ({"amount": "99999999999"}, 400, "amount must be a positive number with at most 2 decimals, e.g. 12.50"),
    ({"amount": 12.5}, 422, None),
    ({"issue_date": "2026-12-08", "due_date": "2026-12-07"}, 400, "due date can't be before the issue date."),
    ({"status": "late"}, 400, "unknown status 'late'. Choose from: draft, sent, paid, void"),
    ({"client_id": 9}, 400, "no client with ID 9."),
    ({"client_id": 99999999999}, 400, "no client with ID 99999999999."),
    ({"description": "x" * 501}, 400, "description must be at most 500 characters."),
    ({"issue_date": "08/12/2026"}, 400, "date must be YYYY-MM-DD, e.g. 2026-12-08"),
    ({"due_date": "2026-02-30"}, 400, "date must be YYYY-MM-DD, e.g. 2026-12-08"),
    ({"number": "INV-9999"}, 422, None),
    ({"status": None}, 422, None),
])
def test_create_validation(staff, make_client, client, database_url, change, status, detail):
    acme = make_client("Acme Ltd")
    body = {"client_id": acme["id"], "amount": "10.00", **change}

    response = client.post("/invoices", json=body, headers=staff["headers"])

    assert response.status_code == status
    if detail:
        assert response.json() == {"detail": detail}
    assert audit_actions(database_url) == []


def test_500_character_description_is_accepted(make_invoice):
    assert len(make_invoice(description="x" * 500)["description"]) == 500


def test_missing_client_id_or_amount_is_422(staff, client):
    assert client.post("/invoices", json={"amount": "10.00"}, headers=staff["headers"]).status_code == 422
    assert client.post("/invoices", json={"client_id": 1}, headers=staff["headers"]).status_code == 422


# I4
def test_patch_changes_only_sent_fields(staff, make_invoice, make_client, client):
    invoice = make_invoice(issue_date="2026-11-01", description="Old", amount="100.00")
    globex = make_client("Globex")

    response = client.patch(
        f"/invoices/{invoice['id']}",
        json={"status": "Sent", "amount": "1200.00", "client_id": globex["id"]},
        headers=staff["headers"],
    )

    assert response.status_code == 200
    patched = response.json()
    assert patched["status"] == "sent"
    assert patched["amount_display"] == "£1,200.00"
    assert patched["client"] == {"id": globex["id"], "name": "Globex"}
    for unchanged in ("number", "issue_date", "due_date", "description", "created_by", "created_at"):
        assert patched[unchanged] == invoice[unchanged]


def test_patch_due_before_existing_issue_date_is_400(staff, make_invoice, client):
    invoice = make_invoice(issue_date="2026-11-01")
    response = client.patch(f"/invoices/{invoice['id']}", json={"due_date": "2026-10-31"}, headers=staff["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "due date can't be before the issue date."}
    assert client.get(f"/invoices/{invoice['id']}", headers=staff["headers"]).json() == invoice


def test_patch_both_dates_checks_the_resulting_pair(staff, make_invoice, client):
    invoice = make_invoice(issue_date="2026-11-01")  # due 2026-12-01
    response = client.patch(
        f"/invoices/{invoice['id']}", json={"issue_date": "2027-01-01", "due_date": "2027-01-31"}, headers=staff["headers"]
    )
    assert response.status_code == 200
    assert client.patch(f"/invoices/{invoice['id']}", json={"issue_date": "2027-02-01"}, headers=staff["headers"]).status_code == 400


@pytest.mark.parametrize("body", [{"number": "INV-9999"}, {"amount": None}, {"bogus": 1}, {"amount": 5}])
def test_patch_number_null_unknown_or_numeric_amount_is_422(staff, make_invoice, client, body):
    invoice = make_invoice()
    assert client.patch(f"/invoices/{invoice['id']}", json=body, headers=staff["headers"]).status_code == 422


def test_patch_validation_is_400(staff, make_invoice, client):
    invoice = make_invoice()
    for body, detail in [
        ({"status": "late"}, "unknown status 'late'. Choose from: draft, sent, paid, void"),
        ({"client_id": 9}, "no client with ID 9."),
        ({"amount": "-1"}, "amount must be a positive number with at most 2 decimals, e.g. 12.50"),
    ]:
        response = client.patch(f"/invoices/{invoice['id']}", json=body, headers=staff["headers"])
        assert response.status_code == 400
        assert response.json() == {"detail": detail}


def test_patch_that_changes_nothing_keeps_updated_at(staff, make_invoice, client, database_url):
    invoice = make_invoice(amount="1200.00")
    response = client.patch(
        f"/invoices/{invoice['id']}", json={"amount": "1200", "status": "DRAFT"}, headers=staff["headers"]
    )
    assert response.status_code == 200
    assert response.json()["updated_at"] == invoice["updated_at"]
    assert audit_actions(database_url) == ["create"]


# I5
def test_overdue_is_only_sent_and_past_due(staff, make_invoice, client):
    month_before = iso(YESTERDAY - timedelta(days=30))
    late = make_invoice(issue_date=month_before, due_date=iso(YESTERDAY), status="sent")
    paid = make_invoice(issue_date=month_before, due_date=iso(YESTERDAY), status="paid")
    due_today = make_invoice(issue_date=month_before, due_date=iso(TODAY), status="sent")

    assert late["is_overdue"] is True
    assert paid["is_overdue"] is False
    assert due_today["is_overdue"] is False

    assert numbers(client.get("/invoices?status=overdue", headers=staff["headers"])) == [late["number"]]
    assert numbers(client.get("/invoices?status=OVERDUE", headers=staff["headers"])) == [late["number"]]


def test_unknown_status_filter_is_400(staff, client):
    response = client.get("/invoices?status=late", headers=staff["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "unknown status 'late'. Choose from: draft, sent, paid, void, overdue"}


def test_bad_date_filter_is_400(staff, client):
    response = client.get("/invoices?issued_from=yesterday", headers=staff["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "date must be YYYY-MM-DD, e.g. 2026-12-08"}


# I6
def test_search_and_filters(staff, make_client, make_invoice, client):
    acme = make_client("Acme Ltd")
    globex = make_client("Globex")
    a = make_invoice(client_id=acme["id"], issue_date="2026-11-01", description="November consultancy", status="sent")
    b = make_invoice(client_id=acme["id"], issue_date="2026-11-15", description="500 widgets")
    c = make_invoice(client_id=globex["id"], issue_date="2026-12-01", description="Save 50% today", status="paid")
    d = make_invoice(client_id=globex["id"], issue_date="2026-12-05", description="Under_score")

    def find(**params):
        return numbers(client.get("/invoices", params=params, headers=staff["headers"]))

    # q: number, client name, description; ignoring case.
    assert find(q="inv-0002") == [b["number"]]
    assert find(q="GLOBEX") == [d["number"], c["number"]]
    assert find(q="consult") == [a["number"]]
    # Wildcards are escaped: 50% is not "50 then anything".
    assert find(q="50%") == [c["number"]]
    assert find(q="r_s") == [d["number"]]
    assert find(q="_") == [d["number"]]  # not "any one character"
    # Single filters.
    assert find(client_id=acme["id"]) == [b["number"], a["number"]]
    assert find(status="draft") == [d["number"], b["number"]]
    assert find(issued_from="2026-11-15") == [d["number"], c["number"], b["number"]]
    assert find(issued_to="2026-12-01") == [c["number"], b["number"], a["number"]]
    # Inclusive at both ends.
    assert find(issued_from="2026-11-15", issued_to="2026-12-01") == [c["number"], b["number"]]
    # Combined.
    assert find(client_id=globex["id"], status="draft") == [d["number"]]
    assert find(q="acme", issued_from="2026-11-10") == [b["number"]]
    assert find(client_id=acme["id"], status="paid") == []
    assert find(client_id=99999999999) == []


# I7
def test_paging_totals_and_order(staff, make_invoice, client):
    for n in range(25):
        make_invoice(issue_date=iso(date(2026, 1, 1) + timedelta(days=n)), amount="10.50")
    same_day = [make_invoice(issue_date="2026-01-01", amount="1.00") for _ in range(2)]

    body = client.get("/invoices?page=2&page_size=10", headers=staff["headers"]).json()

    assert (body["page"], body["page_size"], body["total"], body["pages"]) == (2, 10, 27, 3)
    assert len(body["items"]) == 10
    assert body["total_pence"] == 25 * 1050 + 2 * 100
    assert body["total_display"] == "£264.50"
    assert body["items"][0]["issue_date"] == "2026-01-15"  # newest first

    last = client.get("/invoices?page=3&page_size=10", headers=staff["headers"]).json()["items"]
    # Same issue date: the newest id comes first.
    assert [i["number"] for i in last[-3:]] == [same_day[1]["number"], same_day[0]["number"], "INV-0001"]


def test_empty_list_totals(staff, client):
    body = client.get("/invoices", headers=staff["headers"]).json()
    assert body == {
        "items": [], "page": 1, "page_size": 20, "total": 0, "pages": 0,
        "total_pence": 0, "total_display": "£0.00", "overdue_count": 0,
    }


def test_totals_follow_the_filter(staff, make_invoice, client):
    make_invoice(amount="10.00", status="sent")
    make_invoice(amount="5.00")
    body = client.get("/invoices?status=sent", headers=staff["headers"]).json()
    assert (body["total"], body["total_pence"]) == (1, 1000)


def test_overdue_count_covers_all_pages_and_follows_the_filters(staff, make_client, make_invoice, client):
    globex = make_client("Globex")
    issued = iso(YESTERDAY - timedelta(days=30))
    late = {"issue_date": issued, "due_date": iso(YESTERDAY), "status": "sent"}
    for _ in range(3):
        make_invoice(**late)
    make_invoice(**late, client_id=globex["id"])
    # Not overdue: wrong status, or due today.
    for status in ("draft", "paid", "void"):
        make_invoice(**{**late, "status": status})
    make_invoice(issue_date=issued, due_date=iso(TODAY), status="sent")

    def counts(**params):
        response = client.get("/invoices", params=params, headers=staff["headers"])
        assert response.status_code == 200, response.text
        body = response.json()
        return len(body["items"]), body["total"], body["overdue_count"]

    assert counts() == (8, 8, 4)
    # The same count on every page, even one past the end.
    assert counts(page=1, page_size=2) == (2, 8, 4)
    assert counts(page=4, page_size=2) == (2, 8, 4)
    assert counts(page=9, page_size=2) == (0, 8, 4)
    # Only matching invoices are counted.
    assert counts(client_id=globex["id"]) == (1, 1, 1)
    assert counts(q="globex", status="sent") == (1, 1, 1)
    assert counts(status="overdue", page_size=1) == (1, 4, 4)
    assert counts(status="paid") == (1, 1, 0)


def test_overdue_count_follows_the_issue_date_filters(staff, make_invoice, client):
    for issued in ("2026-01-01", "2026-01-15", "2026-02-01"):
        make_invoice(issue_date=issued, due_date="2026-02-10", status="sent")
    make_invoice(issue_date="2026-01-15", due_date="2026-02-10", status="paid")

    def counts(**params):
        response = client.get("/invoices", params=params, headers=staff["headers"])
        assert response.status_code == 200, response.text
        body = response.json()
        return body["total"], body["overdue_count"]

    # Inclusive at both ends, alone and combined.
    assert counts(issued_from="2026-01-15") == (3, 2)
    assert counts(issued_to="2026-01-15") == (3, 2)
    assert counts(issued_from="2026-01-15", issued_to="2026-01-15") == (2, 1)
    assert counts(issued_from="2026-02-02") == (0, 0)


# I8
def test_staff_cannot_delete(staff, make_invoice, client):
    invoice = make_invoice()
    response = client.delete(f"/invoices/{invoice['id']}", headers=staff["headers"])
    assert response.status_code == 403
    assert response.json() == {"detail": "admin only."}


def test_admin_deletes_a_draft(admin, make_invoice, client):
    invoice = make_invoice()
    response = client.delete(f"/invoices/{invoice['id']}", headers=admin["headers"])
    assert response.status_code == 200
    assert response.json() == invoice
    assert client.get(f"/invoices/{invoice['id']}", headers=admin["headers"]).status_code == 404


@pytest.mark.parametrize("status", ["sent", "paid", "void"])
def test_admin_cannot_delete_a_non_draft(admin, make_invoice, client, database_url, status):
    invoice = make_invoice(status=status)

    response = client.delete(f"/invoices/{invoice['id']}", headers=admin["headers"])

    assert response.status_code == 409
    assert response.json() == NOT_DRAFT
    assert client.get(f"/invoices/{invoice['id']}", headers=admin["headers"]).status_code == 200
    assert "delete" not in audit_actions(database_url)


@pytest.mark.parametrize("amount", ["12.5000000000000000000000000001", "1e999999"])
def test_extreme_amounts_give_400_on_create_and_patch(admin, client, make_invoice, amount):
    invoice = make_invoice()
    body = {"client_id": invoice["client"]["id"], "amount": amount}
    for response in (
        client.post("/invoices", json=body, headers=admin["headers"]),
        client.patch(f"/invoices/{invoice['id']}", json={"amount": amount}, headers=admin["headers"]),
    ):
        assert response.status_code == 400
        assert response.json() == {
            "detail": "amount must be a positive number with at most 2 decimals, e.g. 12.50"
        }


def test_default_due_date_past_year_9999_gives_400(admin, client, make_client):
    body = {"client_id": make_client("Acme Ltd")["id"], "amount": "1.00", "issue_date": "9999-12-31"}

    response = client.post("/invoices", json=body, headers=admin["headers"])
    assert response.status_code == 400
    assert response.json() == {"detail": "date must be YYYY-MM-DD, e.g. 2026-12-08"}

    # With a due date there is nothing to work out, so the same day is fine.
    body["due_date"] = "9999-12-31"
    assert client.post("/invoices", json=body, headers=admin["headers"]).status_code == 201


# I9
@pytest.mark.parametrize("invoice_id", [7, 99999999999])
def test_missing_id_is_404(admin, client, invoice_id):
    message = {"detail": f"no invoice with ID {invoice_id}."}
    for response in (
        client.get(f"/invoices/{invoice_id}", headers=admin["headers"]),
        client.patch(f"/invoices/{invoice_id}", json={"status": "sent"}, headers=admin["headers"]),
        client.patch(f"/invoices/{invoice_id}", json={"number": "x"}, headers=admin["headers"]),
        client.delete(f"/invoices/{invoice_id}", headers=admin["headers"]),
    ):
        assert response.status_code == 404
        assert response.json() == message


def test_staff_deleting_missing_invoice_gets_403(staff, client):
    response = client.delete("/invoices/7", headers=staff["headers"])
    assert response.status_code == 403
    assert response.json() == {"detail": "admin only."}


def test_invoices_need_a_token(client):
    assert client.get("/invoices").status_code == 401
    assert client.post("/invoices", json={}).status_code == 401
    assert client.get("/invoices/1").status_code == 401
    assert client.patch("/invoices/1", json={}).status_code == 401
    assert client.delete("/invoices/1").status_code == 401
