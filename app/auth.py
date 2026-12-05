"""Accounts, invite links and sign-in sessions.

- An admin creates an account (username + email). The app gives back a one-time
  invite link; the admin sends it to the person, who opens it and picks a password.
- The same kind of link resets a forgotten password (the admin makes a new one).
- Passwords are hashed with scrypt (Python standard library).
- Sessions are random tokens in an HttpOnly cookie. Only a SHA-256 of each token
  (session or invite) is stored, so a copy of the database can't be used to sign in.
"""

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request

from . import config, db

COOKIE_NAME = "coach_session"

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
MAX_PASSWORD = 256

# scrypt cost: 16 MiB of memory per hash.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1


class AuthError(ValueError):
    """A user-facing problem with an auth request."""


# ------------------------------------------------------------ hashing

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b64(salt)}${b64(dk)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(dk)
        got = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt),
                             n=int(n), r=int(r), p=int(p), dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


# A hash to check against when the username doesn't exist, so that both cases take the same time.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _later(**delta) -> str:
    return (datetime.now(timezone.utc) + timedelta(**delta)).replace(microsecond=0).isoformat()


def _expired(iso: str) -> bool:
    return datetime.fromisoformat(iso) <= datetime.now(timezone.utc)


# ------------------------------------------------------------ users

def check_password_rules(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AuthError(f"The password needs at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise AuthError(f"The password can have at most {MAX_PASSWORD} characters.")


def public_user(row: dict) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "is_admin": bool(row["is_admin"]),
        "disabled": bool(row["disabled"]),
        "has_password": row["password_hash"] is not None,
        "created_at": row["created_at"],
        "password_set_at": row["password_set_at"],
        "last_login_at": row["last_login_at"],
    }


def get_user(conn: db.Conn, user_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def find_user(conn: db.Conn, ident: str) -> dict | None:
    ident = ident.strip().lower()
    row = conn.execute("SELECT * FROM users WHERE username = ? OR email = ?", (ident, ident)).fetchone()
    return dict(row) if row else None


def create_user(conn: db.Conn, username: str, email: str, is_admin: bool = False) -> dict:
    username, email = username.strip().lower(), email.strip().lower()
    if not USERNAME_RE.match(username):
        raise AuthError("Usernames are 3 to 32 characters: lowercase letters, digits, '.', '_' or '-', "
                        "starting with a letter or digit.")
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise AuthError("That doesn't look like an email address.")
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise AuthError(f"The username '{username}' is taken.")
    if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise AuthError(f"There is already an account for {email}.")
    user_id = conn.insert(
        "INSERT INTO users(username, email, is_admin, created_at) VALUES (?, ?, ?, ?)",
        (username, email, int(is_admin), db.now()),
    )
    return get_user(conn, user_id)


def count_users(conn: db.Conn) -> int:
    return conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]


# ------------------------------------------------------------ invites

def create_invite(conn: db.Conn, user_id: int) -> str:
    """A new one-time link token for choosing a password. Older unused links stop working."""
    conn.execute("UPDATE invites SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (db.now(), user_id))
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO invites(token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash(token), user_id, db.now(), _later(days=config.INVITE_DAYS)),
    )
    return token


def _valid_invite(conn: db.Conn, token: str) -> dict:
    row = conn.execute("SELECT * FROM invites WHERE token_hash = ?", (token_hash(token),)).fetchone()
    if row is None or row["used_at"] is not None:
        raise AuthError("This link has already been used or replaced. Ask for a new one.")
    if _expired(row["expires_at"]):
        raise AuthError("This link has expired. Ask for a new one.")
    user = get_user(conn, row["user_id"])
    if user is None or user["disabled"]:
        raise AuthError("This account is disabled.")
    return {**dict(row), "user": user}


def invite_info(conn: db.Conn, token: str) -> dict:
    inv = _valid_invite(conn, token)
    return {"username": inv["user"]["username"], "email": inv["user"]["email"],
            "has_password": inv["user"]["password_hash"] is not None}


def redeem_invite(conn: db.Conn, token: str, password: str) -> dict:
    """Set the password from a link. Signs the user out everywhere else."""
    inv = _valid_invite(conn, token)
    check_password_rules(password)
    ts = db.now()
    conn.execute("UPDATE invites SET used_at = ? WHERE token_hash = ?", (ts, inv["token_hash"]))
    conn.execute("UPDATE users SET password_hash = ?, password_set_at = ? WHERE id = ?",
                 (hash_password(password), ts, inv["user_id"]))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (inv["user_id"],))
    return get_user(conn, inv["user_id"])


# ------------------------------------------------------------ sessions

def create_session(conn: db.Conn, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions(token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                 (token_hash(token), user_id, db.now(), _later(days=config.SESSION_DAYS)))
    conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (db.now(), user_id))
    return token


def delete_session(conn: db.Conn, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))


def user_for_session(conn: db.Conn, token: str | None) -> dict | None:
    if not token:
        return None
    row = conn.execute(
        "SELECT s.expires_at, u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
        (token_hash(token),),
    ).fetchone()
    if row is None or row["disabled"] or _expired(row["expires_at"]):
        return None
    user = dict(row)
    user.pop("expires_at", None)
    return user


def login(conn: db.Conn, ident: str, password: str) -> dict:
    user = find_user(conn, ident)
    # Always run scrypt, even for unknown users or unset passwords, so timing reveals nothing.
    ok = verify_password(password, (user and user["password_hash"]) or _DUMMY_HASH)
    if not user or not user["password_hash"] or not ok:
        raise AuthError("Wrong username or password.")
    if user["disabled"]:
        raise AuthError("This account is disabled.")
    return user


# ------------------------------------------------------------ sign-in throttling

class Throttle:
    """At most `limit` failed sign-ins per key in `window` seconds (in memory, per process)."""

    def __init__(self, limit: int = 10, window: float = 15 * 60):
        self.limit, self.window = limit, window
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> list[float]:
        cutoff = time.monotonic() - self.window
        recent = [t for t in self._fails.get(key, []) if t > cutoff]
        self._fails[key] = recent
        return recent

    def blocked(self, *keys: str) -> bool:
        with self._lock:
            return any(len(self._recent(k)) >= self.limit for k in keys)

    def fail(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._recent(k).append(time.monotonic())

    def reset(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)


throttle = Throttle()


# ------------------------------------------------------------ FastAPI dependencies

def current_user(request: Request) -> dict:
    with db.connect() as conn:
        user = user_for_session(conn, request.cookies.get(COOKIE_NAME))
    if user is None:
        raise HTTPException(401, "Please sign in.")
    return user


def current_admin(user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(403, "Only admins can do that.")
    return user
