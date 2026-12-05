"""Storage: Postgres when DATABASE_URL is set (hosted), SQLite otherwise (local development).

All SQL in the app is written once, in SQLite style (`?` and `:name`
placeholders, `ON CONFLICT ... DO ...`, `RETURNING id`). `Conn.execute`
translates the placeholders for Postgres. Rows behave like dicts and can also
be indexed by position (`row[0]`).

Every learner's data carries a user_id. The `problems` table (the LeetCode
cache) and `meta` are shared by everyone.
"""

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One row per problem we know about, shared by all users. List queries fill the
-- summary columns; fetching a single problem fills the detail columns.
CREATE TABLE IF NOT EXISTS problems (
    slug              TEXT PRIMARY KEY,
    number            TEXT,              -- LeetCode frontend id, NULL for manual problems
    title             TEXT NOT NULL,
    difficulty        TEXT,              -- Easy / Medium / Hard
    paid_only         INTEGER NOT NULL DEFAULT 0,
    ac_rate           {REAL},
    tags              TEXT NOT NULL DEFAULT '[]',   -- JSON [{"name","slug"}]
    content_html      TEXT,
    statement         TEXT,
    examples          TEXT,              -- JSON [{"input","output","explanation"}]
    testcases         TEXT,              -- JSON [str], LeetCode exampleTestcaseList
    constraints       TEXT,
    follow_up         TEXT,
    starter_code      TEXT,
    meta              TEXT,              -- JSON LeetCode metaData
    source            TEXT NOT NULL DEFAULT 'leetcode',  -- leetcode / manual
    owner_id          INTEGER,           -- who pasted a manual problem; NULL for LeetCode ones
    listed_at         TEXT,
    detail_fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id              {ID},
    username        TEXT NOT NULL UNIQUE,   -- lowercase
    email           TEXT NOT NULL UNIQUE,   -- lowercase
    password_hash   TEXT,                   -- NULL until the invite link is used
    is_admin        INTEGER NOT NULL DEFAULT 0,
    disabled        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    password_set_at TEXT,
    last_login_at   TEXT
);

-- One-time links for choosing a password. Only a SHA-256 of the token is stored.
CREATE TABLE IF NOT EXISTS invites (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at    TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS progress (
    user_id        INTEGER NOT NULL REFERENCES users(id),
    slug           TEXT NOT NULL REFERENCES problems(slug),
    file           TEXT NOT NULL,         -- practice file name, e.g. 0080_remove_duplicates_ii.py
    status         TEXT NOT NULL DEFAULT 'in_progress',  -- in_progress / solved
    stage          INTEGER NOT NULL DEFAULT 1,           -- coaching stage 1..6
    attempts       INTEGER NOT NULL DEFAULT 0,           -- "Check my file" runs
    pattern        TEXT,
    started_at     TEXT NOT NULL,
    solved_at      TEXT,
    updated_at     TEXT NOT NULL,
    last_file_hash TEXT,                  -- last file version shown to the coach
    PRIMARY KEY (user_id, slug)
);

-- The learner's practice file for each problem (replaces problems/*.py).
CREATE TABLE IF NOT EXISTS files (
    user_id    INTEGER NOT NULL REFERENCES users(id),
    slug       TEXT NOT NULL REFERENCES problems(slug),
    filename   TEXT NOT NULL,
    content    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, slug)
);

CREATE TABLE IF NOT EXISTS messages (
    id          {ID},
    user_id     INTEGER NOT NULL REFERENCES users(id),
    slug        TEXT NOT NULL REFERENCES problems(slug),
    role        TEXT NOT NULL,            -- user / assistant
    kind        TEXT NOT NULL DEFAULT 'chat',  -- chat / check / quiz_answers / tool_result
    text        TEXT NOT NULL DEFAULT '', -- what the UI shows
    api_content TEXT NOT NULL,            -- JSON content blocks replayed to the API
    stage       INTEGER,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_user_slug ON messages(user_id, slug, id);

CREATE TABLE IF NOT EXISTS quizzes (
    id          {ID},
    user_id     INTEGER NOT NULL REFERENCES users(id),
    slug        TEXT NOT NULL,
    message_id  INTEGER NOT NULL REFERENCES messages(id),
    payload     TEXT NOT NULL,            -- JSON {"title", "questions": [...]}
    answers     TEXT NOT NULL DEFAULT '{}',  -- JSON {question_index: option_index}
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS slips (
    id         {ID},
    user_id    INTEGER NOT NULL REFERENCES users(id),
    slug       TEXT NOT NULL,
    kind       TEXT NOT NULL,
    detail     TEXT,
    source     TEXT NOT NULL,             -- coach / checker
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS slips_user ON slips(user_id, slug);

CREATE TABLE IF NOT EXISTS checks (
    id         {ID},
    user_id    INTEGER NOT NULL REFERENCES users(id),
    slug       TEXT NOT NULL,
    passed     INTEGER NOT NULL,
    failed     INTEGER NOT NULL,
    errored    INTEGER NOT NULL,
    timed_out  INTEGER NOT NULL,
    result     TEXT NOT NULL,             -- JSON summary of the run
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS checks_user_slug ON checks(user_id, slug, id);

CREATE TABLE IF NOT EXISTS settings (
    user_id INTEGER NOT NULL REFERENCES users(id),
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,                -- JSON
    PRIMARY KEY (user_id, key)
);

-- Coach requests per user per UTC day, for COACH_DAILY_LIMIT.
CREATE TABLE IF NOT EXISTS coach_usage (
    user_id INTEGER NOT NULL REFERENCES users(id),
    day     TEXT NOT NULL,
    coach_requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
)
"""

DIALECT = {
    "sqlite": {"ID": "INTEGER PRIMARY KEY AUTOINCREMENT", "REAL": "REAL"},
    "postgres": {"ID": "BIGSERIAL PRIMARY KEY", "REAL": "DOUBLE PRECISION"},
}

DEFAULT_SETTINGS = {
    "learned_patterns": [
        "read/write pointers",
        "set lookup",
        "running max/min",
        "climb-then-descend",
    ],
}


class LegacyDatabase(RuntimeError):
    """The SQLite file is the old single-user format (schema 1)."""


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


# ------------------------------------------------------------ connection wrapper

class Row(dict):
    """A dict that can also be indexed by column position, like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


_NAMED = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")


def to_postgres(sql: str) -> str:
    sql = sql.replace("%", "%%").replace("?", "%s")
    return _NAMED.sub(r"%(\1)s", sql)


def _sqlite_row(cursor, values):
    return Row(zip([d[0] for d in cursor.description], values))


def _pg_row_factory(cursor):
    names = [c.name for c in cursor.description] if cursor.description else []

    def make(values):
        return Row(zip(names, values))

    return make


class Conn:
    def __init__(self, raw, kind: str):
        self.raw = raw
        self.kind = kind

    @property
    def is_postgres(self) -> bool:
        return self.kind == "postgres"

    def execute(self, sql: str, params=()):
        if self.is_postgres:
            return self.raw.execute(to_postgres(sql), params)
        return self.raw.execute(sql, params)

    def insert(self, sql: str, params=()) -> int:
        """Run an INSERT ... RETURNING id and give back the new id."""
        return self.execute(sql + " RETURNING id", params).fetchone()["id"]

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def backend() -> str:
    return "postgres" if config.DATABASE_URL else "sqlite"


def _open(path: Path | None = None) -> Conn:
    if path is None and config.DATABASE_URL:
        import psycopg

        raw = psycopg.connect(config.DATABASE_URL, row_factory=_pg_row_factory)
        return Conn(raw, "postgres")
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(path, timeout=10)
    raw.row_factory = _sqlite_row
    raw.execute("PRAGMA foreign_keys = ON")
    return Conn(raw, "sqlite")


@contextmanager
def connect(path: Path | None = None):
    conn = _open(path)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def schema_statements(kind: str) -> list[str]:
    sql = SCHEMA
    for key, value in DIALECT[kind].items():
        sql = sql.replace("{" + key + "}", value)
    sql = re.sub(r"--[^\n]*", "", sql)  # comments may contain ';'
    return [stmt.strip() for stmt in sql.split(";") if stmt.strip()]


def init(path: Path | None = None) -> None:
    with connect(path) as conn:
        if conn.kind == "sqlite":
            legacy = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'progress'").fetchone()
            if legacy:
                cols = [r["name"] for r in conn.execute("PRAGMA table_info(progress)")]
                if "user_id" not in cols:
                    raise LegacyDatabase(
                        "This SQLite file uses the old single-user format. Point COACH_DB at a new file, "
                        "and use `python -m app.migrate_legacy` to copy its data into an account.")
        for stmt in schema_statements(conn.kind):
            conn.execute(stmt)
        set_meta(conn, "schema_version", str(SCHEMA_VERSION))


# ------------------------------------------------------------ meta & settings

def get_meta(conn: Conn, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: Conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_setting(conn: Conn, user_id: int, key: str):
    row = conn.execute("SELECT value FROM settings WHERE user_id = ? AND key = ?", (user_id, key)).fetchone()
    if row is None:
        return DEFAULT_SETTINGS.get(key)
    return json.loads(row["value"])


def set_setting(conn: Conn, user_id: int, key: str, value) -> None:
    conn.execute(
        "INSERT INTO settings(user_id, key, value) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
        (user_id, key, json.dumps(value)),
    )


# ---------------------------------------------------------------- problems

PROBLEM_JSON_FIELDS = ("tags", "examples", "testcases", "meta")


def problem_from_row(row: dict | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for f in PROBLEM_JSON_FIELDS:
        if d.get(f) is not None:
            d[f] = json.loads(d[f])
    d["paid_only"] = bool(d["paid_only"])
    return d


def upsert_problem_summary(conn: Conn, q: dict) -> None:
    conn.execute(
        """INSERT INTO problems(slug, number, title, difficulty, paid_only, ac_rate, tags, source, listed_at)
           VALUES (:slug, :number, :title, :difficulty, :paid_only, :ac_rate, :tags, 'leetcode', :ts)
           ON CONFLICT(slug) DO UPDATE SET
             number = excluded.number, title = excluded.title, difficulty = excluded.difficulty,
             paid_only = excluded.paid_only, ac_rate = excluded.ac_rate, tags = excluded.tags,
             listed_at = excluded.listed_at
           WHERE problems.source = 'leetcode'""",
        {
            "slug": q["slug"],
            "number": q.get("number"),
            "title": q["title"],
            "difficulty": q.get("difficulty"),
            "paid_only": int(bool(q.get("paid_only"))),
            "ac_rate": q.get("ac_rate"),
            "tags": json.dumps(q.get("tags") or []),
            "ts": now(),
        },
    )


def upsert_problem_detail(conn: Conn, p: dict) -> None:
    conn.execute(
        """INSERT INTO problems(slug, number, title, difficulty, paid_only, ac_rate, tags, content_html,
               statement, examples, testcases, constraints, follow_up, starter_code, meta, source,
               owner_id, detail_fetched_at)
           VALUES (:slug, :number, :title, :difficulty, :paid_only, :ac_rate, :tags, :content_html,
               :statement, :examples, :testcases, :constraints, :follow_up, :starter_code, :meta, :source,
               :owner_id, :ts)
           ON CONFLICT(slug) DO UPDATE SET
             number = excluded.number, title = excluded.title, difficulty = excluded.difficulty,
             paid_only = excluded.paid_only, ac_rate = COALESCE(excluded.ac_rate, problems.ac_rate),
             tags = excluded.tags, content_html = excluded.content_html, statement = excluded.statement,
             examples = excluded.examples, testcases = excluded.testcases,
             constraints = excluded.constraints, follow_up = excluded.follow_up,
             starter_code = excluded.starter_code, meta = excluded.meta, source = excluded.source,
             owner_id = excluded.owner_id, detail_fetched_at = excluded.detail_fetched_at""",
        {
            "slug": p["slug"],
            "number": p.get("number"),
            "title": p["title"],
            "difficulty": p.get("difficulty"),
            "paid_only": int(bool(p.get("paid_only"))),
            "ac_rate": p.get("ac_rate"),
            "tags": json.dumps(p.get("tags") or []),
            "content_html": p.get("content_html"),
            "statement": p.get("statement"),
            "examples": json.dumps(p.get("examples") or []),
            "testcases": json.dumps(p.get("testcases") or []),
            "constraints": p.get("constraints"),
            "follow_up": p.get("follow_up"),
            "starter_code": p.get("starter_code"),
            "meta": json.dumps(p.get("meta")) if p.get("meta") is not None else None,
            "source": p.get("source", "leetcode"),
            "owner_id": p.get("owner_id"),
            "ts": now(),
        },
    )


def get_problem(conn: Conn, slug: str) -> dict | None:
    return problem_from_row(conn.execute("SELECT * FROM problems WHERE slug = ?", (slug,)).fetchone())


# ---------------------------------------------------------------- progress & files

def get_progress(conn: Conn, user_id: int, slug: str) -> dict | None:
    row = conn.execute("SELECT * FROM progress WHERE user_id = ? AND slug = ?", (user_id, slug)).fetchone()
    return dict(row) if row else None


def ensure_progress(conn: Conn, user_id: int, slug: str, file: str) -> dict:
    ts = now()
    conn.execute(
        """INSERT INTO progress(user_id, slug, file, started_at, updated_at) VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(user_id, slug) DO UPDATE SET file = excluded.file""",
        (user_id, slug, file, ts, ts),
    )
    return get_progress(conn, user_id, slug)


PROGRESS_FIELDS = {"status", "stage", "attempts", "pattern", "solved_at", "last_file_hash"}


def update_progress(conn: Conn, user_id: int, slug: str, **fields) -> None:
    if not fields:
        return
    unknown = set(fields) - PROGRESS_FIELDS
    if unknown:
        raise ValueError(f"unknown progress fields: {sorted(unknown)}")
    fields["updated_at"] = now()
    cols = ", ".join(f"{k} = :{k}" for k in fields)
    conn.execute(f"UPDATE progress SET {cols} WHERE user_id = :user_id AND slug = :slug",
                 {**fields, "user_id": user_id, "slug": slug})


def get_file(conn: Conn, user_id: int, slug: str) -> dict | None:
    row = conn.execute("SELECT filename, content, updated_at FROM files WHERE user_id = ? AND slug = ?",
                       (user_id, slug)).fetchone()
    return dict(row) if row else None


def create_file(conn: Conn, user_id: int, slug: str, filename: str, content: str) -> bool:
    """Create the practice file unless one exists. Returns True when it was created."""
    if get_file(conn, user_id, slug) is not None:
        return False
    conn.execute(
        "INSERT INTO files(user_id, slug, filename, content, updated_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, slug, filename, content, now()),
    )
    return True


def save_file(conn: Conn, user_id: int, slug: str, content: str) -> None:
    conn.execute("UPDATE files SET content = ?, updated_at = ? WHERE user_id = ? AND slug = ?",
                 (content, now(), user_id, slug))


def add_slip(conn: Conn, user_id: int, slug: str, kind: str, detail: str | None, source: str) -> None:
    conn.execute(
        "INSERT INTO slips(user_id, slug, kind, detail, source, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, slug, kind, detail, source, now()),
    )


# ---------------------------------------------------------------- coach usage

def coach_requests_today(conn: Conn, user_id: int) -> int:
    row = conn.execute("SELECT coach_requests FROM coach_usage WHERE user_id = ? AND day = ?",
                       (user_id, today())).fetchone()
    return row["coach_requests"] if row else 0


def count_coach_request(conn: Conn, user_id: int) -> None:
    conn.execute(
        "INSERT INTO coach_usage(user_id, day, coach_requests) VALUES (?, ?, 1) "
        "ON CONFLICT(user_id, day) DO UPDATE SET coach_requests = coach_usage.coach_requests + 1",
        (user_id, today()),
    )


def reserve_coach_request(user_id: int, limit: int) -> bool:
    """Count one coach request now, in its own committed transaction, so parallel requests
    can't all slip under the limit. Returns False (and takes the count back) if over it."""
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO coach_usage(user_id, day, coach_requests) VALUES (?, ?, 1) "
            "ON CONFLICT(user_id, day) DO UPDATE SET coach_requests = coach_usage.coach_requests + 1 "
            "RETURNING coach_requests",
            (user_id, today()),
        ).fetchone()
        if limit and row["coach_requests"] > limit:
            release_coach_request_in(conn, user_id)
            return False
    return True


def release_coach_request(user_id: int) -> None:
    """Give back a reserved request whose coach call failed."""
    with connect() as conn:
        release_coach_request_in(conn, user_id)


def release_coach_request_in(conn: Conn, user_id: int) -> None:
    conn.execute("UPDATE coach_usage SET coach_requests = coach_requests - 1 "
                 "WHERE user_id = ? AND day = ? AND coach_requests > 0", (user_id, today()))
