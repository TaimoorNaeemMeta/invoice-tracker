"""Turns invoices into CSV text (SPEC.md section 8).

api.py encodes the text as UTF-8 with a BOM so Excel shows £ and accents.
"""

import csv
import io

HEADER = ["Number", "Client", "Issue date", "Due date", "Status", "Overdue",
          "Amount", "Description", "Created by"]

# A cell starting with one of these could run as a formula in a spreadsheet.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def guard(text):
    """Put ' in front of text a spreadsheet would treat as a formula."""
    if text.startswith(FORMULA_STARTS):
        return "'" + text
    return text


def plain_amount(pence):
    """120000 -> "1200.00": no £ and no commas, so it reads as a number."""
    return f"{pence // 100}.{pence % 100:02d}"


def invoices_csv(invoices, today):
    """Return the CSV text for these invoice rows (from storage.list_invoices).

    Rows end with \\r\\n, csv.writer's default. today decides "Overdue".
    """
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADER)
    for invoice in invoices:
        overdue = invoice["status"] == "sent" and invoice["due_date"] < today
        writer.writerow([
            guard(invoice["number"]),
            guard(invoice["client_name"]),
            invoice["issue_date"].isoformat(),
            invoice["due_date"].isoformat(),
            guard(invoice["status"]),
            "yes" if overdue else "no",
            plain_amount(invoice["amount_pence"]),
            guard(invoice["description"]),
            guard(invoice["created_by_name"]),
        ])
    return out.getvalue()
