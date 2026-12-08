"""Unit tests for security.py (SPEC.md section 9.2). No database needed."""

from datetime import datetime, timedelta, timezone

import jwt
import pytest

import security
import validation


def test_hash_then_verify_is_true():
    hashed = security.hash_password("correct-horse")
    assert security.verify_password("correct-horse", hashed) is True


def test_wrong_password_is_false():
    hashed = security.hash_password("correct-horse")
    assert security.verify_password("wrong-horse", hashed) is False


def test_hash_73_bytes_raises_value_error_with_our_message():
    # 60 characters, but 73 bytes: "é" is 2 bytes in UTF-8.
    password = "é" * 13 + "a" * 47
    assert len(password) <= 64 and len(password.encode("utf-8")) == 73
    with pytest.raises(ValueError) as error:
        security.hash_password(password)
    assert str(error.value) == validation.PASSWORD_CHARS_ERROR


def test_verify_1000_characters_is_false_without_raising():
    hashed = security.hash_password("correct-horse")
    assert security.verify_password("x" * 1000, hashed) is False


def test_same_password_hashed_twice_differs():
    assert security.hash_password("correct-horse") != security.hash_password("correct-horse")


def test_token_decodes_to_right_sub():
    token = security.make_token(42, "staff")
    assert security.read_token(token) == 42
    claims = jwt.decode(token, security.get_jwt_secret(), algorithms=["HS256"])
    assert claims["sub"] == "42" and claims["role"] == "staff"


def test_expired_token_is_rejected(jwt_secret):
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    token = jwt.encode({"sub": "1", "role": "admin", "exp": past}, jwt_secret, algorithm="HS256")
    with pytest.raises(ValueError):
        security.read_token(token)


def test_token_signed_with_other_secret_is_rejected():
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    token = jwt.encode(
        {"sub": "1", "role": "admin", "exp": future},
        "a-completely-different-secret-of-32-plus-chars",
        algorithm="HS256",
    )
    with pytest.raises(ValueError):
        security.read_token(token)


def test_garbage_token_is_rejected():
    with pytest.raises(ValueError):
        security.read_token("not-a-token")


@pytest.mark.parametrize("secret", [None, "too-short"])
def test_missing_or_short_jwt_secret_refuses(monkeypatch, secret):
    if secret is None:
        monkeypatch.delenv("JWT_SECRET")
    else:
        monkeypatch.setenv("JWT_SECRET", secret)
    with pytest.raises(RuntimeError) as error:
        security.get_jwt_secret()
    assert str(error.value) == "JWT_SECRET must be set in .env (at least 32 characters)."
