"""The web API (FastAPI). Only this file knows about HTTP.

Run it with:  uvicorn api:app --reload   (docs at http://127.0.0.1:8000/docs)
It returns JSON and never prints.
"""

import json
import os
from contextlib import asynccontextmanager
from datetime import date, timezone
from functools import cache
from math import ceil
from typing import Annotated

import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import AfterValidator, BaseModel, ConfigDict

import exports
import money
import security
import storage
import validation

load_dotenv()

LOGIN_FAILED = "incorrect email or password."
SELF_CHANGE = "you can't change your own role or deactivate yourself."


@asynccontextmanager
async def lifespan(app):
    # Refuse to start without a proper secret (SPEC.md section 3.2).
    security.get_jwt_secret()
    storage.init_db(os.environ["DATABASE_URL"])
    yield


class LateJsonRequest(Request):
    """A request that remembers malformed JSON instead of raising at once."""

    json_error = None

    async def json(self):
        try:
            return await super().json()
        except (ValueError, RecursionError) as error:  # not JSON, not UTF-8, or nested too deep
            self.json_error = error
            return None  # counts as a missing body, so it still ends in a 422


class LateJsonRoute(APIRoute):
    """Report malformed JSON only after the 401, 403 and 404 checks.

    FastAPI reads the body before it runs the dependencies, so it would
    answer 422 first. SPEC.md section 7 wants 401 -> 403 -> 404 -> 422.
    """

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def late_json_handler(request: Request):
            request = LateJsonRequest(request.scope, request.receive)
            try:
                return await handler(request)
            except RequestValidationError:
                error = request.json_error
                if error is None:
                    raise
                # The same shape as FastAPI's own malformed JSON error.
                is_json_error = isinstance(error, json.JSONDecodeError)
                raise RequestValidationError([{
                    "type": "json_invalid",
                    "loc": ("body", error.pos if is_json_error else 0),
                    "msg": "JSON decode error",
                    "input": {},
                    "ctx": {"error": error.msg if is_json_error else "Body can't be read as JSON"},
                }])

        return late_json_handler


app = FastAPI(title="Invoice Tracker", lifespan=lifespan)
app.router.route_class = LateJsonRoute  # must be set before the endpoints below

# Lets the Vite page on port 5173 call the API (SPEC.md section 5.5).
# Content-Disposition is exposed so the page can read the CSV file name.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(ValueError)
async def value_error_to_400(request: Request, error: ValueError):
    """Validation functions raise ValueError with the section 7 text."""
    return JSONResponse(status_code=400, content={"detail": str(error)})


@app.exception_handler(storage.Conflict)
async def conflict_to_409(request: Request, error: storage.Conflict):
    """storage.py raises Conflict when the data clashes, e.g. a taken email."""
    return JSONResponse(status_code=409, content={"detail": str(error)})


# ---------------------------------------------------------------- helpers

# Paging for every list endpoint (SPEC.md section 5.2). Out-of-range values
# give FastAPI's own 422.
PAGE = Query(1, ge=1)
PAGE_SIZE = Query(20, ge=1, le=100)


def refuse_nul(text):
    # An HTTPException, because Pydantic would turn a ValueError into a 422.
    if "\x00" in text:
        raise HTTPException(400, validation.TEXT_ERROR)
    return text


# Use Text, not str, for every text field, search and filter: PostgreSQL text
# can't hold a NUL character, so one would end in a 500. Only passwords and the
# login stay str, because they have their own answers (SPEC.md section 7).
Text = Annotated[str, AfterValidator(refuse_nul)]


def page_out(items, total, page, page_size):
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": ceil(total / page_size),
    }

def iso_utc(moment):
    """2026-12-08 14:03:11+00 -> "2026-12-08T14:03:11Z"."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def user_out(user):
    """The user object from SPEC.md section 5.3. Never includes password_hash."""
    return {
        "id": user["id"],
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "is_active": user["is_active"],
        "created_at": iso_utc(user["created_at"]),
    }


@cache
def dummy_hash():
    """A hash to check against when the email is unknown, so a wrong email
    takes as long as a wrong password and the timing gives nothing away."""
    return bcrypt.hashpw(b"no-such-user-password", bcrypt.gensalt()).decode("ascii")


# ---------------------------------------------------------------- auth

class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    password: str


@app.post("/auth/login")
def login(body: LoginIn, database_url: str = Depends(security.get_database_url)):
    user = storage.get_user_by_email(database_url, validation.normalize_email(body.email))

    if user is None:
        security.verify_password(body.password, dummy_hash())
        ok = False
    else:
        ok = security.verify_password(body.password, user["password_hash"]) and user["is_active"]

    if not ok:
        # Same answer for unknown email, wrong password and inactive user, so
        # the response never reveals which emails exist. The audit row keeps
        # the email exactly as it was tried.
        storage.log_login(database_url, user["id"] if user else None, body.email, ok=False)
        raise HTTPException(401, LOGIN_FAILED, headers=security.BEARER)

    storage.log_login(database_url, user["id"], user["email"], ok=True)

    return {
        "access_token": security.make_token(user["id"], user["role"]),
        "token_type": "bearer",
        "user": user_out(user),
    }


@app.get("/auth/me")
def me(user: dict = Depends(security.current_user)):
    return user_out(user)


# ---------------------------------------------------------------- users (admin only)

class UserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Text
    name: Text
    role: Text
    password: str


class UserPatch(BaseModel):
    # Fields left out are not changed. The default None is never checked,
    # but a None that is SENT fails the type check, so null gives 422.
    model_config = ConfigDict(extra="forbid")
    name: Text = None
    role: Text = None
    is_active: bool = None
    password: str = None


def existing_user(user_id: int, database_url: str = Depends(security.get_database_url)):
    """Load the user in the URL, or 404. As a dependency it runs before the
    body is checked, so a missing id gives 404 before any 422 (section 7)."""
    user = storage.get_user(database_url, user_id)
    if user is None:
        raise HTTPException(404, f"no user with ID {user_id}.")
    return user


@app.get("/users")
def list_users(
    admin: dict = Depends(security.require_admin),
    page: int = PAGE,
    page_size: int = PAGE_SIZE,
    database_url: str = Depends(security.get_database_url),
):
    users, total = storage.list_users(database_url, page, page_size)
    return page_out([user_out(user) for user in users], total, page, page_size)


@app.post("/users", status_code=201)
def create_user(
    body: UserIn,
    admin: dict = Depends(security.require_admin),
    database_url: str = Depends(security.get_database_url),
):
    email = validation.normalize_email(body.email)
    validation.check_email(email)
    name = validation.clean_user_name(body.name)
    role = validation.parse_role(body.role)
    password_hash = security.hash_password(body.password)
    user = storage.add_user(database_url, admin, email, name, role, password_hash)
    return user_out(user)


@app.patch("/users/{user_id}")
def update_user(
    body: UserPatch,
    admin: dict = Depends(security.require_admin),
    target: dict = Depends(existing_user),
    database_url: str = Depends(security.get_database_url),
):
    sent = body.model_dump(exclude_unset=True)
    changes = {}
    if "name" in sent:
        changes["name"] = validation.clean_user_name(sent["name"])
    if "role" in sent:
        changes["role"] = validation.parse_role(sent["role"])
    if "is_active" in sent:
        changes["is_active"] = sent["is_active"]

    # An admin can't lock themselves out (SPEC.md section 4).
    if target["id"] == admin["id"]:
        if changes.get("role", target["role"]) != target["role"] or changes.get("is_active") is False:
            raise ValueError(SELF_CHANGE)

    password_hash = security.hash_password(sent["password"]) if "password" in sent else None
    user = storage.update_user(database_url, admin, target["id"], changes, password_hash)
    if user is None:  # deleted between the two queries
        raise HTTPException(404, f"no user with ID {target['id']}.")
    return user_out(user)


# ---------------------------------------------------------------- clients

class ClientIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Text
    email: Text = ""


class ClientPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Text = None
    email: Text = None


def client_out(client):
    """The client object from SPEC.md section 5.3."""
    return {
        "id": client["id"],
        "name": client["name"],
        "email": client["email"],
        "invoice_count": client["invoice_count"],
        "created_at": iso_utc(client["created_at"]),
        "updated_at": iso_utc(client["updated_at"]),
    }


def client_not_found(client_id):
    return HTTPException(404, f"no client with ID {client_id}.")


def existing_client(client_id: int, database_url: str = Depends(security.get_database_url)):
    """Load the client in the URL, or 404 (before the body is checked)."""
    client = storage.get_client(database_url, client_id)
    if client is None:
        raise client_not_found(client_id)
    return client


@app.get("/clients")
def list_clients(
    user: dict = Depends(security.current_user),
    q: Text = "",
    page: int = PAGE,
    page_size: int = PAGE_SIZE,
    database_url: str = Depends(security.get_database_url),
):
    clients, total = storage.list_clients(database_url, q, page, page_size)
    return page_out([client_out(client) for client in clients], total, page, page_size)


@app.post("/clients", status_code=201)
def create_client(
    body: ClientIn,
    user: dict = Depends(security.current_user),
    database_url: str = Depends(security.get_database_url),
):
    name = validation.clean_client_name(body.name)
    email = validation.clean_client_email(body.email)
    return client_out(storage.add_client(database_url, user, name, email))


@app.get("/clients/{client_id}")
def get_client(
    user: dict = Depends(security.current_user),
    client: dict = Depends(existing_client),
):
    return client_out(client)


@app.patch("/clients/{client_id}")
def update_client(
    body: ClientPatch,
    user: dict = Depends(security.current_user),
    client: dict = Depends(existing_client),
    database_url: str = Depends(security.get_database_url),
):
    sent = body.model_dump(exclude_unset=True)
    changes = {}
    if "name" in sent:
        changes["name"] = validation.clean_client_name(sent["name"])
    if "email" in sent:
        changes["email"] = validation.clean_client_email(sent["email"])
    updated = storage.update_client(database_url, user, client["id"], changes)
    if updated is None:
        raise client_not_found(client["id"])
    return client_out(updated)


@app.delete("/clients/{client_id}")
def delete_client(
    admin: dict = Depends(security.require_admin),
    client: dict = Depends(existing_client),
    database_url: str = Depends(security.get_database_url),
):
    deleted = storage.delete_client(database_url, admin, client["id"])
    if deleted is None:
        raise client_not_found(client["id"])
    return client_out(deleted)


# ---------------------------------------------------------------- invoices

def today():
    """The server's local date. Overdue is worked out from it, never stored."""
    return date.today()


class InvoiceIn(BaseModel):
    # amount is a string: a JSON number fails the type check with 422.
    model_config = ConfigDict(extra="forbid")
    client_id: int
    amount: Text
    issue_date: Text = None
    due_date: Text = None
    description: Text = ""
    status: Text = "draft"


class InvoicePatch(BaseModel):
    # number is not a field, so sending it gives 422 (extra="forbid").
    model_config = ConfigDict(extra="forbid")
    client_id: int = None
    amount: Text = None
    issue_date: Text = None
    due_date: Text = None
    description: Text = None
    status: Text = None


def parse_amount(text):
    """money.parse_amount, plus a cap: amount_pence is an INTEGER column, so
    a bigger amount would make the database fail with a 500."""
    pence = money.parse_amount(text)
    if pence > storage.MAX_ID:
        raise ValueError(money.AMOUNT_ERROR)
    return pence


def invoice_out(invoice, on_date):
    """The invoice object from SPEC.md section 5.3."""
    return {
        "id": invoice["id"],
        "number": invoice["number"],
        "client": {"id": invoice["client_id"], "name": invoice["client_name"]},
        "issue_date": invoice["issue_date"].isoformat(),
        "due_date": invoice["due_date"].isoformat(),
        "amount_pence": invoice["amount_pence"],
        "amount_display": money.format_pence(invoice["amount_pence"]),
        "description": invoice["description"],
        "status": invoice["status"],
        "is_overdue": invoice["status"] == "sent" and invoice["due_date"] < on_date,
        "created_by": {"id": invoice["created_by"], "name": invoice["created_by_name"]},
        "created_at": iso_utc(invoice["created_at"]),
        "updated_at": iso_utc(invoice["updated_at"]),
    }


def invoice_not_found(invoice_id):
    return HTTPException(404, f"no invoice with ID {invoice_id}.")


def existing_invoice(invoice_id: int, database_url: str = Depends(security.get_database_url)):
    """Load the invoice in the URL, or 404 (before the body is checked)."""
    invoice = storage.get_invoice(database_url, invoice_id)
    if invoice is None:
        raise invoice_not_found(invoice_id)
    return invoice


def invoice_filters(
    q: Text = "",
    status: Text = "",
    client_id: int | None = None,
    issued_from: Text = "",
    issued_to: Text = "",
):
    """The filters shared by the invoice list and the CSV export."""
    return {
        "q": q,
        "status": validation.parse_status_filter(status) if status else None,
        "client_id": client_id,
        "issued_from": validation.parse_date(issued_from) if issued_from else None,
        "issued_to": validation.parse_date(issued_to) if issued_to else None,
    }


@app.get("/invoices")
def list_invoices(
    user: dict = Depends(security.current_user),
    filters: dict = Depends(invoice_filters),
    page: int = PAGE,
    page_size: int = PAGE_SIZE,
    database_url: str = Depends(security.get_database_url),
):
    on_date = today()
    invoices, total, total_pence, overdue_count = storage.list_invoices(
        database_url, filters, on_date, page, page_size
    )
    result = page_out([invoice_out(i, on_date) for i in invoices], total, page, page_size)
    result["total_pence"] = total_pence
    result["total_display"] = money.format_pence(total_pence)
    result["overdue_count"] = overdue_count
    return result


# Declared BEFORE /invoices/{invoice_id}, or "export.csv" would be read as an id.
@app.get("/invoices/export.csv")
def export_invoices(
    user: dict = Depends(security.current_user),
    filters: dict = Depends(invoice_filters),
    database_url: str = Depends(security.get_database_url),
):
    on_date = today()
    invoices, _, _, _ = storage.list_invoices(database_url, filters, on_date)
    text = exports.invoices_csv(invoices, on_date)
    return Response(
        content=text.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="invoices-{on_date.isoformat()}.csv"'},
    )


@app.post("/invoices", status_code=201)
def create_invoice(
    body: InvoiceIn,
    user: dict = Depends(security.current_user),
    database_url: str = Depends(security.get_database_url),
):
    on_date = today()
    amount_pence = parse_amount(body.amount)
    issue_date = validation.parse_date(body.issue_date) if body.issue_date is not None else on_date
    due_date = (
        validation.parse_date(body.due_date) if body.due_date is not None
        else validation.default_due_date(issue_date)
    )
    validation.check_due_date(issue_date, due_date)
    description = validation.check_description(body.description)
    status = validation.parse_status(body.status)
    invoice = storage.add_invoice(
        database_url, user, body.client_id, issue_date, due_date, amount_pence, description, status
    )
    return invoice_out(invoice, on_date)


@app.get("/invoices/{invoice_id}")
def get_invoice(
    user: dict = Depends(security.current_user),
    invoice: dict = Depends(existing_invoice),
):
    return invoice_out(invoice, today())


@app.patch("/invoices/{invoice_id}")
def update_invoice(
    body: InvoicePatch,
    user: dict = Depends(security.current_user),
    invoice: dict = Depends(existing_invoice),
    database_url: str = Depends(security.get_database_url),
):
    sent = body.model_dump(exclude_unset=True)
    changes = {}
    if "client_id" in sent:
        changes["client_id"] = sent["client_id"]
    if "amount" in sent:
        changes["amount_pence"] = parse_amount(sent["amount"])
    if "issue_date" in sent:
        changes["issue_date"] = validation.parse_date(sent["issue_date"])
    if "due_date" in sent:
        changes["due_date"] = validation.parse_date(sent["due_date"])
    if "description" in sent:
        changes["description"] = validation.check_description(sent["description"])
    if "status" in sent:
        changes["status"] = validation.parse_status(sent["status"])
    updated = storage.update_invoice(database_url, user, invoice["id"], changes)
    if updated is None:
        raise invoice_not_found(invoice["id"])
    return invoice_out(updated, today())


@app.delete("/invoices/{invoice_id}")
def delete_invoice(
    admin: dict = Depends(security.require_admin),
    invoice: dict = Depends(existing_invoice),
    database_url: str = Depends(security.get_database_url),
):
    deleted = storage.delete_invoice(database_url, admin, invoice["id"])
    if deleted is None:
        raise invoice_not_found(invoice["id"])
    return invoice_out(deleted, today())


# ---------------------------------------------------------------- audit log (admin only)

def audit_out(row):
    return {
        "id": row["id"],
        "created_at": iso_utc(row["created_at"]),
        "user_id": row["user_id"],
        "user_email": row["user_email"],
        "action": row["action"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "details": row["details"],
    }


@app.get("/audit")
def list_audit(
    admin: dict = Depends(security.require_admin),
    entity_type: Text | None = None,
    entity_id: int | None = None,
    user_id: int | None = None,
    action: Text | None = None,
    page: int = PAGE,
    page_size: int = PAGE_SIZE,
    database_url: str = Depends(security.get_database_url),
):
    filters = {"entity_type": entity_type, "entity_id": entity_id, "user_id": user_id, "action": action}
    rows, total = storage.list_audit(database_url, filters, page, page_size)
    return page_out([audit_out(row) for row in rows], total, page, page_size)
