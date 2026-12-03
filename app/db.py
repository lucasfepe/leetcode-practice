"""SQLite storage (data/coach.db, committed to Git).

The journal mode stays at the default (DELETE) so there are never -wal/-shm
side files to forget: after every committed transaction the single .db file
is complete and safe to `git add`.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One row per problem we know about. List queries fill the summary columns;
-- fetching a single problem fills the detail columns.
CREATE TABLE IF NOT EXISTS problems (
    slug              TEXT PRIMARY KEY,
    number            TEXT,              -- LeetCode frontend id, NULL for manual problems
    title             TEXT NOT NULL,
    difficulty        TEXT,              -- Easy / Medium / Hard
    paid_only         INTEGER NOT NULL DEFAULT 0,
    ac_rate           REAL,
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
    listed_at         TEXT,
    detail_fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS progress (
    slug           TEXT PRIMARY KEY REFERENCES problems(slug),
    file           TEXT NOT NULL,         -- path relative to repo root
    status         TEXT NOT NULL DEFAULT 'in_progress',  -- in_progress / solved
    stage          INTEGER NOT NULL DEFAULT 1,           -- coaching stage 1..6
    attempts       INTEGER NOT NULL DEFAULT 0,           -- "Check my file" runs
    pattern        TEXT,
    started_at     TEXT NOT NULL,
    solved_at      TEXT,
    updated_at     TEXT NOT NULL,
    last_file_hash TEXT                   -- last file version shown to the coach
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT NOT NULL REFERENCES problems(slug),
    role        TEXT NOT NULL,            -- user / assistant
    kind        TEXT NOT NULL DEFAULT 'chat',  -- chat / check / quiz_answers / tool_result
    text        TEXT NOT NULL DEFAULT '', -- what the UI shows
    api_content TEXT NOT NULL,            -- JSON content blocks replayed to the API
    stage       INTEGER,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_slug ON messages(slug, id);

CREATE TABLE IF NOT EXISTS quizzes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT NOT NULL,
    message_id  INTEGER NOT NULL REFERENCES messages(id),
    payload     TEXT NOT NULL,            -- JSON {"title", "questions": [...]}
    answers     TEXT NOT NULL DEFAULT '{}',  -- JSON {question_index: option_index}
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS slips (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    slug       TEXT NOT NULL,
    kind       TEXT NOT NULL,
    detail     TEXT,
    source     TEXT NOT NULL,             -- coach / checker
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    slug       TEXT NOT NULL,
    passed     INTEGER NOT NULL,
    failed     INTEGER NOT NULL,
    errored    INTEGER NOT NULL,
    timed_out  INTEGER NOT NULL,
    result     TEXT NOT NULL,             -- JSON from the runner
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL                   -- JSON
);
"""

DEFAULT_SETTINGS = {
    "learned_patterns": [
        "read/write pointers",
        "set lookup",
        "running max/min",
        "climb-then-descend",
    ],
}


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init(path: Path | None = None) -> None:
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                (key, json.dumps(value)),
            )


@contextmanager
def connect(path: Path | None = None):
    conn = _connect(path or config.DB_PATH)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_setting(conn: sqlite3.Connection, key: str):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return DEFAULT_SETTINGS.get(key)
    return json.loads(row["value"])


def set_setting(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value)),
    )


# ---------------------------------------------------------------- problems

PROBLEM_JSON_FIELDS = ("tags", "examples", "testcases", "meta")


def problem_from_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for f in PROBLEM_JSON_FIELDS:
        if d.get(f) is not None:
            d[f] = json.loads(d[f])
    d["paid_only"] = bool(d["paid_only"])
    return d


def upsert_problem_summary(conn: sqlite3.Connection, q: dict) -> None:
    conn.execute(
        """INSERT INTO problems(slug, number, title, difficulty, paid_only, ac_rate, tags, source, listed_at)
           VALUES (:slug, :number, :title, :difficulty, :paid_only, :ac_rate, :tags, 'leetcode', :ts)
           ON CONFLICT(slug) DO UPDATE SET
             number = excluded.number, title = excluded.title, difficulty = excluded.difficulty,
             paid_only = excluded.paid_only, ac_rate = excluded.ac_rate, tags = excluded.tags,
             listed_at = excluded.listed_at""",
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


def upsert_problem_detail(conn: sqlite3.Connection, p: dict) -> None:
    conn.execute(
        """INSERT INTO problems(slug, number, title, difficulty, paid_only, ac_rate, tags, content_html,
               statement, examples, testcases, constraints, follow_up, starter_code, meta, source,
               detail_fetched_at)
           VALUES (:slug, :number, :title, :difficulty, :paid_only, :ac_rate, :tags, :content_html,
               :statement, :examples, :testcases, :constraints, :follow_up, :starter_code, :meta, :source,
               :ts)
           ON CONFLICT(slug) DO UPDATE SET
             number = excluded.number, title = excluded.title, difficulty = excluded.difficulty,
             paid_only = excluded.paid_only, ac_rate = COALESCE(excluded.ac_rate, problems.ac_rate),
             tags = excluded.tags, content_html = excluded.content_html, statement = excluded.statement,
             examples = excluded.examples, testcases = excluded.testcases,
             constraints = excluded.constraints, follow_up = excluded.follow_up,
             starter_code = excluded.starter_code, meta = excluded.meta, source = excluded.source,
             detail_fetched_at = excluded.detail_fetched_at""",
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
            "ts": now(),
        },
    )


def get_problem(conn: sqlite3.Connection, slug: str) -> dict | None:
    return problem_from_row(conn.execute("SELECT * FROM problems WHERE slug = ?", (slug,)).fetchone())


# ---------------------------------------------------------------- progress

def get_progress(conn: sqlite3.Connection, slug: str) -> dict | None:
    row = conn.execute("SELECT * FROM progress WHERE slug = ?", (slug,)).fetchone()
    return dict(row) if row else None


def ensure_progress(conn: sqlite3.Connection, slug: str, file: str) -> dict:
    ts = now()
    conn.execute(
        """INSERT INTO progress(slug, file, started_at, updated_at) VALUES (?, ?, ?, ?)
           ON CONFLICT(slug) DO UPDATE SET file = excluded.file""",
        (slug, file, ts, ts),
    )
    return get_progress(conn, slug)


def update_progress(conn: sqlite3.Connection, slug: str, **fields) -> None:
    if not fields:
        return
    fields["updated_at"] = now()
    cols = ", ".join(f"{k} = :{k}" for k in fields)
    conn.execute(f"UPDATE progress SET {cols} WHERE slug = :slug", {**fields, "slug": slug})


def add_slip(conn: sqlite3.Connection, slug: str, kind: str, detail: str | None, source: str) -> None:
    conn.execute(
        "INSERT INTO slips(slug, kind, detail, source, created_at) VALUES (?, ?, ?, ?, ?)",
        (slug, kind, detail, source, now()),
    )
