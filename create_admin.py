"""Create the first admin from the command line (SPEC.md section 3.3).

    python create_admin.py admin@example.com "Ada Admin"

It asks for the password twice and never prints it. No audit row is written.
"""

import os
import sys
from getpass import getpass

import psycopg
from dotenv import load_dotenv

import security
import storage
import validation


def main(argv):
    if len(argv) != 3:
        print('Usage: python create_admin.py EMAIL "NAME"')
        return 1

    email = validation.normalize_email(argv[1])
    name = argv[2].strip()
    try:
        validation.check_email(email)
        if not name:
            raise ValueError("name must not be empty.")
    except ValueError as error:
        print(f"Error: {error}")
        return 1

    load_dotenv()
    database_url = os.environ["DATABASE_URL"]
    storage.init_db(database_url)
    duplicate = f"Error: a user with email {email} already exists."
    if storage.get_user_by_email(database_url, email):
        print(duplicate)
        return 1

    password = getpass("Password: ")
    if getpass("Password again: ") != password:
        print("Error: the passwords don't match.")
        return 1
    try:
        password_hash = security.hash_password(password)
    except ValueError as error:
        print(f"Error: {error}")
        return 1

    try:
        user = storage.create_user(database_url, email, name, "admin", password_hash)
    except psycopg.errors.UniqueViolation:
        # Someone took the email while we were asking for the password.
        print(duplicate)
        return 1

    print(f"Created admin #{user['id']} {user['email']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
