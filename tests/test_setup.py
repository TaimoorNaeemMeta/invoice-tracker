"""The database setup files are safe (SPEC.md section 10.2).

These tests read the files as text, so they need no database. They never
open .env itself, only the public .env.example.
"""

import re
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).parent.parent
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")


def published_ports():
    """Every entry under "ports:" in docker-compose.yml, without comments."""
    ports, inside = [], False
    for line in COMPOSE.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text.startswith("ports:"):
            assert text == "ports:", "write the ports as a list, one per line"
            inside = True
        elif inside and text.startswith("- "):
            ports.append(text[2:].strip().strip("\"'"))
        else:
            inside = False
    return ports


# D1: without an address in front, Docker opens the port to the whole network.
def test_database_port_is_open_to_this_computer_only():
    assert sorted(published_ports()) == ["127.0.0.1:5433:5432", "[::1]:5433:5432"]


# D2: ":?" makes Docker Compose stop when the password is missing or blank.
def test_compose_requires_a_database_password():
    values = re.findall(r"^\s*POSTGRES_PASSWORD:\s*(.+)$", COMPOSE, re.MULTILINE)
    assert values == ["${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set in .env}"]


# D3: a password in the repository is public, so the example must not have one.
def test_example_settings_hold_no_database_password():
    example = dotenv_values(ROOT / ".env.example", interpolate=False)
    assert example["POSTGRES_PASSWORD"] == ""
    for name in ("DATABASE_URL", "TEST_DATABASE_URL"):
        assert "://invoices:YOUR_PASSWORD@localhost:5433/" in example[name]
