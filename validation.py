"""Input checks. Each one raises ValueError with the exact text from SPEC.md
section 7, and api.py turns that into a 400 response.

Nothing in this file prints anything or knows about HTTP.
"""

PASSWORD_LENGTH_ERROR = "password must be 8 to 64 characters."
PASSWORD_CHARS_ERROR = "password contains characters that can't be used; try a different one."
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
