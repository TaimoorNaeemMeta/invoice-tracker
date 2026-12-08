"""Passwords, login tokens and the "who is calling?" checks (SPEC.md section 3).

- hash_password / verify_password wrap bcrypt.
- make_token / read_token make and check the JWT a user gets at login.
- current_user and require_admin are FastAPI dependencies. Every endpoint
  except POST /auth/login uses one of them.
"""

import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException

import storage
import validation

JWT_SECRET_ERROR = "JWT_SECRET must be set in .env (at least 32 characters)."
NOT_LOGGED_IN = "not logged in."
INVALID_TOKEN = "invalid or expired token."
ADMIN_ONLY = "admin only."

# 401 responses tell the client which kind of login is expected.
BEARER = {"WWW-Authenticate": "Bearer"}


# ---------------------------------------------------------------- passwords

def hash_password(plain):
    """Return a bcrypt hash of the password.

    Raises ValueError with the section 7 text if the password is too short,
    too long, or something bcrypt can't hash, so the API answers 400, not 500.
    """
    validation.check_password(plain)
    try:
        return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
    except ValueError:
        # Backstop: check_password should already have caught this.
        raise ValueError(validation.PASSWORD_CHARS_ERROR)


def verify_password(plain, hashed):
    """True if the password matches the hash. Never raises for odd input."""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("ascii"))
    except ValueError:
        # For example a 1,000-character password: it can't match anything.
        return False


# ---------------------------------------------------------------- tokens

def get_jwt_secret():
    """Return JWT_SECRET, or raise if it is missing or too short to be safe."""
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError(JWT_SECRET_ERROR)
    return secret


def make_token(user_id, role):
    """Make a signed login token that lasts TOKEN_HOURS (default 8)."""
    hours = float(os.environ.get("TOKEN_HOURS", "8"))
    claims = {
        "sub": str(user_id),
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=hours),
    }
    return jwt.encode(claims, get_jwt_secret(), algorithm="HS256")


def read_token(token):
    """Return the user id inside a token.

    Raises ValueError if the token is garbage, expired, or signed with a
    different secret.
    """
    try:
        claims = jwt.decode(
            token,
            get_jwt_secret(),
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        return int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise ValueError(INVALID_TOKEN)


# ---------------------------------------------------------------- dependencies

def get_database_url():
    """Which database the API uses. The tests replace this with the test DB."""
    return os.environ["DATABASE_URL"]


def current_user(
    authorization: str | None = Header(default=None),
    database_url: str = Depends(get_database_url),
):
    """Return the logged-in user (a dict), or answer 401.

    The user is read from the database on every request, so a deactivated
    user is locked out at once and a role change works at once.
    """
    if authorization is None:
        raise HTTPException(401, NOT_LOGGED_IN, headers=BEARER)

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, INVALID_TOKEN, headers=BEARER)

    try:
        user_id = read_token(token.strip())
    except ValueError:
        raise HTTPException(401, INVALID_TOKEN, headers=BEARER)

    user = storage.get_user(database_url, user_id)
    if user is None or not user["is_active"]:
        raise HTTPException(401, INVALID_TOKEN, headers=BEARER)
    return user


def require_admin(user: dict = Depends(current_user)):
    """Like current_user, but staff get 403."""
    if user["role"] != "admin":
        raise HTTPException(403, ADMIN_ONLY)
    return user
