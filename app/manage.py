"""Command-line tools for FixFlow administration.

Create a staff account (you will be asked for the password, which is not echoed):
    python -m app.manage create-staff manager@example.com
"""

import getpass
import sqlite3
import sys

from .auth import MIN_PASSWORD_LENGTH, create_staff
from .db import init_db


def main(argv):
    if len(argv) != 3 or argv[1] != "create-staff":
        print("Usage: python -m app.manage create-staff EMAIL")
        return 2

    email = argv[2]
    init_db()
    password = getpass.getpass(f"Password (at least {MIN_PASSWORD_LENGTH} characters): ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
        return 1
    if getpass.getpass("Repeat password: ") != password:
        print("Passwords do not match.")
        return 1

    try:
        create_staff(email, password)
    except sqlite3.IntegrityError:
        print("An account with that email already exists.")
        return 1
    print(f"Created staff account for {email.strip().lower()}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
