"""CSV export tests: E1-E4 from SPEC.md section 9.3."""

from datetime import date, timedelta

import exports
import storage

HEADER = "Number,Client,Issue date,Due date,Status,Overdue,Amount,Description,Created by"
BOM = b"\xef\xbb\xbf"


def lines(response):
    """The CSV rows as text, without the BOM. Rows end with \\r\\n."""
    text = response.content.decode("utf-8-sig")
    assert text.endswith("\r\n")
    return text[:-2].split("\r\n")


# E1
def test_export_headers_bom_and_header_row(staff, client):
    response = client.get("/invoices/export.csv", headers=staff["headers"])

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == (
        f'attachment; filename="invoices-{date.today().isoformat()}.csv"'
    )
    assert response.content.startswith(BOM + HEADER.encode() + b"\r\n")
    # No matching rows: only the header row.
    assert lines(response) == [HEADER]


# E2
def test_export_applies_filters(staff, make_invoice, client):
    make_invoice(description="Widgets", status="sent")
    make_invoice(description="Gadgets", status="sent")
    make_invoice(description="Widgets", status="paid")

    by_status = lines(client.get("/invoices/export.csv?status=sent", headers=staff["headers"]))
    by_q = lines(client.get("/invoices/export.csv?q=widget", headers=staff["headers"]))
    both = lines(client.get("/invoices/export.csv?q=widget&status=paid", headers=staff["headers"]))

    assert [row.split(",")[0] for row in by_status[1:]] == ["INV-0002", "INV-0001"]
    assert [row.split(",")[0] for row in by_q[1:]] == ["INV-0003", "INV-0001"]
    assert [row.split(",")[0] for row in both[1:]] == ["INV-0003"]


def test_export_holds_every_row_not_one_page(staff, make_invoice, client):
    for _ in range(25):
        make_invoice()
    response = client.get("/invoices/export.csv?page_size=10", headers=staff["headers"])
    assert len(lines(response)) == 26


def test_export_bad_filter_is_400(staff, client):
    response = client.get("/invoices/export.csv?status=late", headers=staff["headers"])
    assert response.status_code == 400


# E3
def test_export_row_format_and_formula_guard(staff, make_client, make_invoice, client):
    yesterday = date.today() - timedelta(days=1)
    acme = make_client("Acme Ltd")
    make_invoice(
        client_id=acme["id"], amount="1200.00", issue_date=(yesterday - timedelta(days=30)).isoformat(),
        due_date=yesterday.isoformat(), status="sent", description="November consultancy",
    )
    evil = make_client("=cmd")
    make_invoice(client_id=evil["id"], amount="1234567.89", issue_date="2026-01-01", description="@SUM(1)")

    rows = lines(client.get("/invoices/export.csv", headers=staff["headers"]))

    first = (
        f"INV-0001,Acme Ltd,{(yesterday - timedelta(days=30)).isoformat()},{yesterday.isoformat()},"
        "sent,yes,1200.00,November consultancy,Ada Admin"
    )
    assert rows == [HEADER, first, "INV-0002,'=cmd,2026-01-01,2026-01-31,draft,no,1234567.89,'@SUM(1),Ada Admin"]


def test_export_quotes_commas_and_keeps_pound_signs(staff, make_client, make_invoice, client):
    make_invoice(client_id=make_client("Café, Ltd")["id"], description="£5 off")
    response = client.get("/invoices/export.csv", headers=staff["headers"])
    assert lines(response)[1].startswith('INV-0001,"Café, Ltd",')
    assert "£5 off" in lines(response)[1]


def test_exports_are_not_audited(staff, make_invoice, client, database_url):
    make_invoice()
    with storage.connect(database_url) as connection:
        before = connection.execute("SELECT count(*) AS n FROM audit_log").fetchone()["n"]
    client.get("/invoices/export.csv", headers=staff["headers"])
    with storage.connect(database_url) as connection:
        after = connection.execute("SELECT count(*) AS n FROM audit_log").fetchone()["n"]
    assert after == before


def test_guard_covers_every_dangerous_start():
    for start in ("=", "+", "-", "@", "\t", "\r"):
        assert exports.guard(start + "x") == "'" + start + "x"
    assert exports.guard("Acme") == "Acme"
    assert exports.guard("") == ""


# E4
def test_export_needs_a_token(client):
    response = client.get("/invoices/export.csv")
    assert response.status_code == 401
    assert response.json() == {"detail": "not logged in."}


def test_staff_may_export(staff, client):
    assert client.get("/invoices/export.csv", headers=staff["headers"]).status_code == 200
