"""Staff accounts: password hashing, authentication and the login requirement.

Passwords are hashed with scrypt from the standard library, so no extra package
is needed. Sessions live in a signed cookie (see SessionMiddleware in main.py).
"""

import hashlib
import hmac
import os

from fastapi import HTTPException, Request

from .db import get_conn

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
MIN_PASSWORD_LENGTH = 10


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p), dklen=32,
        )
    except ValueError:
        return False
    return hmac.compare_digest(digest, bytes.fromhex(digest_hex))


# Checked when the email is unknown, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def create_staff(email: str, password: str) -> int:
    """Create a staff account. Raises sqlite3.IntegrityError if the email exists."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO staff_users (email, password_hash) VALUES (?, ?)",
            (email.strip().lower(), hash_password(password)),
        )
        return cur.lastrowid


def authenticate(email: str, password: str):
    """Return the staff id if the email and password match, otherwise None."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, password_hash FROM staff_users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()
    stored = row["password_hash"] if row else _DUMMY_HASH
    ok = verify_password(password, stored)
    return row["id"] if row and ok else None


def session_version(staff_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT session_version FROM staff_users WHERE id = ?", (staff_id,)
        ).fetchone()
    return row["session_version"] if row else -1


def start_session(request: Request, staff_id: int) -> None:
    request.session.clear()  # new session data, to prevent session fixation
    request.session["staff_id"] = staff_id
    request.session["version"] = session_version(staff_id)


def end_sessions(request: Request) -> None:
    """Log out. Bumping the version invalidates every cookie already issued for this account."""
    staff_id = request.session.get("staff_id")
    if staff_id:
        with get_conn() as conn:
            conn.execute(
                "UPDATE staff_users SET session_version = session_version + 1 WHERE id = ?",
                (staff_id,),
            )
    request.session.clear()


def current_staff(request: Request):
    staff_id = request.session.get("staff_id")
    if not staff_id:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, email, session_version FROM staff_users WHERE id = ?", (staff_id,)
        ).fetchone()
    if row is None or row["session_version"] != request.session.get("version"):
        return None
    return {"id": row["id"], "email": row["email"]}


def require_staff(request: Request) -> dict:
    """FastAPI dependency: the request must come from a logged-in staff member."""
    staff = current_staff(request)
    if staff is None:
        raise HTTPException(status_code=401, detail="Log in as staff to continue")
    return staff
