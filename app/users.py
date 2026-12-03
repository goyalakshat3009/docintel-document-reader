"""User accounts, stored in a small SQLite file (no extra server needed)."""
import sqlite3
import uuid
from contextlib import closing

from .config import settings


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.users_db)
    conn.row_factory = sqlite3.Row  # lets us write row["email"]
    return conn


def init_db() -> None:
    # closing() closes the file, "with conn" saves (commits) the change
    with closing(_connect()) as conn, conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                   id TEXT PRIMARY KEY,
                   email TEXT UNIQUE NOT NULL,
                   password_hash TEXT NOT NULL
               )"""
        )


def create_user(email: str, password_hash: str) -> str | None:
    """Return the new user's id, or None if the email is already taken."""
    user_id = str(uuid.uuid4())
    try:
        with closing(_connect()) as conn, conn:
            # the ? placeholders protect us from SQL injection
            conn.execute(
                "INSERT INTO users (id, email, password_hash) VALUES (?, ?, ?)",
                (user_id, email, password_hash),
            )
    except sqlite3.IntegrityError:
        return None
    return user_id


def find_by_email(email: str) -> sqlite3.Row | None:
    with closing(_connect()) as conn:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def find_by_id(user_id: str) -> sqlite3.Row | None:
    with closing(_connect()) as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()