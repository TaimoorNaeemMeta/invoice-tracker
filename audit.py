"""Turns rows into the "details" of an audit row (SPEC.md section 6).

details maps a database column name to [old, new]:
    create  {"field": [None, new]}   every field
    update  {"field": [old, new]}    only the fields that changed
    delete  {"field": [old, None]}   every field
These are pure functions: no database, easy to test.
"""

from datetime import date

# The user columns that go into the audit log. password_hash never does;
# a new or changed password shows up as {"password": "changed"} instead.
USER_FIELDS = ("email", "name", "role", "is_active")

# created_at and updated_at are left out: they change on every save and
# the audit row has its own created_at.
CLIENT_FIELDS = ("name", "email")

# number, created_at, updated_at and created_by are left out (SPEC.md 6.1).
INVOICE_FIELDS = ("client_id", "issue_date", "due_date", "amount_pence", "description", "status")


def _plain(value):
    """Make a value JSON-friendly: dates become "YYYY-MM-DD"."""
    if isinstance(value, date):
        return value.isoformat()
    return value


def fields(row, names):
    """Pick the audited columns from a row dict, ready for JSON."""
    return {name: _plain(row[name]) for name in names}


def user_fields(row):
    return fields(row, USER_FIELDS)


def client_fields(row):
    return fields(row, CLIENT_FIELDS)


def invoice_fields(row):
    return fields(row, INVOICE_FIELDS)


def _same(a, b):
    # In Python True == 1 and False == 0; a change from 1 to True still counts.
    return a == b and type(a) is type(b)


def diff(old, new):
    """Return {key: [old, new]} for only the keys whose values differ.

    A key missing on one side counts as None.
    """
    keys = list(old) + [key for key in new if key not in old]
    return {
        key: [old.get(key), new.get(key)]
        for key in keys
        if not _same(old.get(key), new.get(key))
    }


def created(values):
    """Details for a create: every field as [None, new]."""
    return {key: [None, value] for key, value in values.items()}


def deleted(values):
    """Details for a delete: every field as [old, None]."""
    return {key: [value, None] for key, value in values.items()}
