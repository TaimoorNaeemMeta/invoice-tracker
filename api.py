"""The web API (FastAPI). Only this file knows about HTTP.

Run it with:  uvicorn api:app --reload   (docs at http://127.0.0.1:8000/docs)
It returns JSON and never prints.
"""

import os
from contextlib import asynccontextmanager
from datetime import timezone
from functools import cache
from math import ceil

import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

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


app = FastAPI(title="Invoice Tracker", lifespan=lifespan)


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
    email: str
    name: str
    role: str
    password: str


class UserPatch(BaseModel):
    # Fields left out are not changed. The default None is never checked,
    # but a None that is SENT fails the type check, so null gives 422.
    model_config = ConfigDict(extra="forbid")
    name: str = None
    role: str = None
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
    role = validation.parse_role(body.role)
    password_hash = security.hash_password(body.password)
    user = storage.add_user(database_url, admin, email, body.name.strip(), role, password_hash)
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
        changes["name"] = sent["name"].strip()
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
