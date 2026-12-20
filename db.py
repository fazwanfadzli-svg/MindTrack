"""Database helpers (no ORM, to keep the code easy to explain in the report).

Two kinds of SQL database are supported, and the rest of the app does not need to know which one is in use:

* SQLite (default): one file, instance/mindtrack.db. Good for running on your own laptop.
* PostgreSQL: an online database (for example Neon or Supabase). Used when DATABASE_URL is set in .env
  or on the hosting site. Needed on hosts like Render's free plan, which wipe local files on every restart.

The app's queries are written once, in SQLite style (? placeholders, datetime('now','localtime')).
For PostgreSQL, _to_postgres() rewrites those few SQLite-only parts before running them.
"""
import os
import re
import sqlite3
from datetime import datetime

from flask import g

DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(os.path.dirname(__file__), "instance", "mindtrack.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):  # some hosts still hand out the old spelling
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
USE_POSTGRES = DATABASE_URL.startswith("postgresql://")
KIND = "PostgreSQL (online)" if USE_POSTGRES else "SQLite (local file)"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name     TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('student','counselor')),
    student_id    TEXT DEFAULT '',
    share_with_counselor INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS analyses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    statement   TEXT NOT NULL,
    label       TEXT NOT NULL,
    confidence  REAL NOT NULL,
    crisis      INTEGER NOT NULL DEFAULT 0,
    rule        INTEGER NOT NULL DEFAULT 0,
    followed_up INTEGER NOT NULL DEFAULT 0,
    followed_up_by INTEGER REFERENCES users(id) ON DELETE SET NULL,  -- counselor who followed up
    followed_up_at TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    self_mood   INTEGER CHECK (self_mood BETWEEN 1 AND 5)  -- optional mood tap, NULL if skipped
);
CREATE INDEX IF NOT EXISTS idx_analyses_user ON analyses(user_id, created_at);
CREATE TABLE IF NOT EXISTS assessments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    answers    TEXT NOT NULL,
    depression INTEGER NOT NULL,
    anxiety    INTEGER NOT NULL,
    stress     INTEGER NOT NULL,
    flag       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_assess_user ON assessments(user_id, created_at);
CREATE TABLE IF NOT EXISTS notes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    counselor_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body         TEXT NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

# The same tables for PostgreSQL. Differences: SERIAL ids, DOUBLE PRECISION for the model confidence,
# CITEXT usernames (so "Razif" and "razif" count as the same login, like COLLATE NOCASE in SQLite).
# Times are still stored as text "YYYY-MM-DD HH:MM:SS", exactly like SQLite, so the Python code is unchanged.
PG_NOW = "to_char(LOCALTIMESTAMP, 'YYYY-MM-DD HH24:MI:SS')"
PG_SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS citext;
CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    username      CITEXT NOT NULL UNIQUE,
    full_name     TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('student','counselor')),
    student_id    TEXT DEFAULT '',
    share_with_counselor INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT {PG_NOW}
);
CREATE TABLE IF NOT EXISTS analyses (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    statement   TEXT NOT NULL,
    label       TEXT NOT NULL,
    confidence  DOUBLE PRECISION NOT NULL,
    crisis      INTEGER NOT NULL DEFAULT 0,
    rule        INTEGER NOT NULL DEFAULT 0,
    followed_up INTEGER NOT NULL DEFAULT 0,
    followed_up_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    followed_up_at TEXT,
    created_at  TEXT NOT NULL DEFAULT {PG_NOW},
    self_mood   INTEGER CHECK (self_mood BETWEEN 1 AND 5)
);
CREATE INDEX IF NOT EXISTS idx_analyses_user ON analyses(user_id, created_at);
CREATE TABLE IF NOT EXISTS assessments (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    answers    TEXT NOT NULL,
    depression INTEGER NOT NULL,
    anxiety    INTEGER NOT NULL,
    stress     INTEGER NOT NULL,
    flag       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT {PG_NOW}
);
CREATE INDEX IF NOT EXISTS idx_assess_user ON assessments(user_id, created_at);
CREATE TABLE IF NOT EXISTS notes (
    id           SERIAL PRIMARY KEY,
    student_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    counselor_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body         TEXT NOT NULL,
    created_at   TEXT NOT NULL DEFAULT {PG_NOW}
);
"""


# ── PostgreSQL support ───────────────────────────────────────────────────────
_NOW_RE = re.compile(r"datetime\('now',\s*'localtime'(?:,\s*'([+-]?\d+) (day|hour|minute)s?')?\)", re.I)


def _now_sql(m):
    if m.group(1) is None:
        return PG_NOW
    return f"to_char(LOCALTIMESTAMP + INTERVAL '{int(m.group(1))} {m.group(2)}s', 'YYYY-MM-DD HH24:MI:SS')"


def _to_postgres(sql):
    """Rewrite the few SQLite-only bits of a query so PostgreSQL understands it."""
    sql = sql.replace("%", "%%")                        # psycopg uses % for its own placeholders
    sql = _NOW_RE.sub(_now_sql, sql)                    # datetime('now','localtime','-7 days') -> to_char(...)
    sql = sql.replace("?", "%s")                        # ? placeholders -> %s
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql)             # SQLite LIKE ignores upper/lower case; ILIKE does the same
    if re.match(r"\s*INSERT\b", sql, re.I) and not re.search(r"\bRETURNING\b", sql, re.I):
        sql += " RETURNING id"                          # how PostgreSQL hands back the new row's id
    return sql


class Row:
    """A result row that works like sqlite3.Row: row["name"], row[0], dict(row), and looping over values."""
    __slots__ = ("_keys", "_values")

    def __init__(self, keys, values):
        self._keys, self._values = keys, tuple(values)

    def keys(self):
        return list(self._keys)

    def __getitem__(self, k):
        if isinstance(k, (int, slice)):
            return self._values[k]
        try:
            return self._values[self._keys.index(k)]  # first match wins, like sqlite3.Row
        except ValueError:
            raise IndexError(f"No item with that key: {k}") from None

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return f"Row({dict(zip(self._keys, self._values))})"


class _PgCursor:
    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = None
        keys = [d.name for d in cur.description] if cur.description else []
        self._rows = [Row(keys, r) for r in cur.fetchall()] if cur.description else []
        if keys == ["id"] and self._rows and cur.statusmessage and cur.statusmessage.startswith("INSERT"):
            self.lastrowid = self._rows[0][0]

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None


class _PgConnection:
    """Gives a PostgreSQL connection the same .execute() / .commit() shape as sqlite3."""

    def __init__(self, url):
        import psycopg  # only needed when DATABASE_URL is set
        self._con = psycopg.connect(url, connect_timeout=15)
        # Use the same clock as the Python code (server local time), so "today" means the same thing everywhere.
        offset = datetime.now().astimezone().utcoffset()
        minutes = int(offset.total_seconds() // 60)
        sign = "+" if minutes >= 0 else "-"
        self._con.execute(f"SET TIME ZONE INTERVAL '{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}' HOUR TO MINUTE")
        self._con.commit()

    def execute(self, sql, args=()):
        cur = self._con.cursor()
        cur.execute(_to_postgres(sql), tuple(args))
        return _PgCursor(cur)

    def executescript(self, script):
        self._con.execute(script)

    def commit(self):
        self._con.commit()

    def close(self):
        self._con.close()


def connect():
    """A new connection to whichever database is configured."""
    if USE_POSTGRES:
        return _PgConnection(DATABASE_URL)
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


# ── used by the app ──────────────────────────────────────────────────────────
def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    if USE_POSTGRES:
        con = _PgConnection(DATABASE_URL)
        # a lock so two app workers starting together do not both create the tables
        con.execute("SELECT pg_advisory_xact_lock(4210)")
        con.executescript(PG_SCHEMA)
        con.commit()
        con.close()
        return
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    migrate(con)
    con.commit()
    con.close()


def migrate(con):
    """Bring an existing SQLite database up to date without losing data (safe to run every start)."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(analyses)")}
    if "self_mood" not in cols:  # added for the mood tap (Dec 2026)
        con.execute("ALTER TABLE analyses ADD COLUMN self_mood INTEGER CHECK (self_mood BETWEEN 1 AND 5)")
    if "followed_up_by" not in cols:  # who followed up an alert, and when (Dec 2026)
        con.execute("ALTER TABLE analyses ADD COLUMN followed_up_by INTEGER REFERENCES users(id) ON DELETE SET NULL")
        con.execute("ALTER TABLE analyses ADD COLUMN followed_up_at TEXT")


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid
