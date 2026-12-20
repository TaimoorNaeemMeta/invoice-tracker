"""Input checks. Each one raises ValueError with the exact text from SPEC.md
section 7, and api.py turns that into a 400 response.

Nothing in this file prints anything or knows about HTTP.
"""

import re
from datetime import date, timedelta

PASSWORD_LENGTH_ERROR = "password must be 8 to 64 characters."
PASSWORD_CHARS_ERROR = "password contains characters that can't be used; try a different one."
TEXT_ERROR = "text contains characters that can't be used."
EMAIL_ERROR = "email must look like name@example.com."


def check_password(plain):
    """Check a new password before it is hashed (SPEC.md section 3.1).

    bcrypt only takes up to 72 bytes and refuses a NUL character. 64
    characters can be more than 72 bytes (an emoji is 4 bytes in UTF-8),
    so both the length in characters and the length in bytes are checked.
    """
    if not 8 <= len(plain) <= 64:
        raise ValueError(PASSWORD_LENGTH_ERROR)
    if len(plain.encode("utf-8")) > 72 or "\x00" in plain:
        raise ValueError(PASSWORD_CHARS_ERROR)


ROLES = ("admin", "staff")


def parse_role(text):
    """Return "admin" or "staff" (any case, spaces trimmed)."""
    role = text.strip().lower()
    if role not in ROLES:
        raise ValueError(f"unknown role '{text}'. Choose from: {', '.join(ROLES)}")
    return role


def normalize_email(text):
    """Emails are stored and compared trimmed and lowercase."""
    return text.strip().lower()


def check_email(text):
    """An email must have exactly one @ with text on both sides. Nothing more."""
    parts = text.split("@")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError(EMAIL_ERROR)


def clean_user_name(text):
    """Return the name trimmed; it must not be empty then."""
    name = text.strip()
    if not name:
        raise ValueError("user name can't be empty.")
    return name


def clean_client_name(text):
    """Return the name trimmed; it must then be 1 to 200 characters."""
    name = text.strip()
    if not 1 <= len(name) <= 200:
        raise ValueError("client name must be 1 to 200 characters.")
    return name


def clean_client_email(text):
    """A client's email is optional: "" means none. Otherwise it is checked."""
    email = text.strip()
    if email:
        check_email(email)
    return email


# ---------------------------------------------------------------- invoices

DATE_ERROR = "date must be YYYY-MM-DD, e.g. 2026-12-08"
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
STATUSES = ("draft", "sent", "paid", "void")


def parse_date(text):
    """Turn "2026-12-08" into a date. Only this exact shape is accepted."""
    if not DATE_PATTERN.fullmatch(text):
        raise ValueError(DATE_ERROR)
    try:
        return date.fromisoformat(text)
    except ValueError:  # e.g. 2026-02-30
        raise ValueError(DATE_ERROR)


def parse_status(text):
    """Return draft, sent, paid or void (any case, spaces trimmed)."""
    status = text.strip().lower()
    if status not in STATUSES:
        raise ValueError(f"unknown status '{text}'. Choose from: {', '.join(STATUSES)}")
    return status


def parse_status_filter(text):
    """Like parse_status, but the invoice list also accepts "overdue"."""
    choices = STATUSES + ("overdue",)
    status = text.strip().lower()
    if status not in choices:
        raise ValueError(f"unknown status '{text}'. Choose from: {', '.join(choices)}")
    return status


def check_description(text):
    if len(text) > 500:
        raise ValueError("description must be at most 500 characters.")
    return text


def default_due_date(issue_date):
    """30 days after the issue date. Python has no dates after 9999-12-31."""
    try:
        return issue_date + timedelta(days=30)
    except OverflowError:
        raise ValueError(DATE_ERROR)


def check_due_date(issue_date, due_date):
    if due_date < issue_date:
        raise ValueError("due date can't be before the issue date.")
