"""The web API (FastAPI). Only this file knows about HTTP.

Run it with:  uvicorn api:app --reload   (docs at http://127.0.0.1:8000/docs)
It returns JSON and never prints.
"""

import os
from contextlib import asynccontextmanager
from datetime import timezone
from functools import cache

import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

import security
import storage
import validation

load_dotenv()

LOGIN_FAILED = "incorrect email or password."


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


# ---------------------------------------------------------------- helpers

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
