"""Unit tests for audit.py (SPEC.md section 9.2). No database needed."""

from datetime import date

import audit


def test_diff_returns_only_changed_keys():
    old = {"status": "draft", "amount_pence": 100000, "description": "x"}
    new = {"status": "sent", "amount_pence": 120000, "description": "x"}
    assert audit.diff(old, new) == {
        "status": ["draft", "sent"],
        "amount_pence": [100000, 120000],
    }


def test_diff_is_empty_when_nothing_changed():
    row = {"name": "Sam", "is_active": True}
    assert audit.diff(row, dict(row)) == {}


def test_diff_handles_none():
    assert audit.diff({"a": None, "b": 1}, {"a": "x", "b": None}) == {
        "a": [None, "x"],
        "b": [1, None],
    }
    assert audit.diff({"a": None}, {"a": None}) == {}


def test_diff_treats_missing_key_as_none():
    assert audit.diff({}, {"a": 1}) == {"a": [None, 1]}
    assert audit.diff({"a": 1}, {}) == {"a": [1, None]}


def test_diff_sees_1_to_true_as_a_change():
    assert audit.diff({"a": 1}, {"a": True}) == {"a": [1, True]}


def test_created_and_deleted_cover_every_field():
    values = {"name": "Sam", "is_active": True}
    assert audit.created(values) == {"name": [None, "Sam"], "is_active": [None, True]}
    assert audit.deleted(values) == {"name": ["Sam", None], "is_active": [True, None]}


def test_fields_writes_dates_as_text_and_skips_the_rest():
    row = {"issue_date": date(2026, 11, 1), "secret": "no", "status": "sent"}
    assert audit.fields(row, ("issue_date", "status")) == {
        "issue_date": "2026-11-01",
        "status": "sent",
    }


def test_user_fields_never_include_the_password_hash():
    row = {"email": "a@b.c", "name": "A", "role": "staff", "is_active": True, "password_hash": "$2b$..."}
    assert "password_hash" not in audit.user_fields(row)
