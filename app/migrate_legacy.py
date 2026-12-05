"""Copies the old single-user data (data/coach.db + problems/*.py) into one account.

    python -m app.migrate_legacy --username lucas

Run it once, after the account exists (python -m app.manage create-user ...).
It writes to DATABASE_URL when set (the hosted Postgres), else to the local
SQLite file. The old files are only read, never changed. It refuses to run
if the account already has practice data, so it can't copy twice.
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import auth, config, db

LEGACY_DB = config.DATA_DIR / "coach.db"
LEGACY_PROBLEMS = config.ROOT / "problems"


def _rows(src: sqlite3.Connection, table: str) -> list[dict]:
    exists = src.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    if not exists:
        return []
    return [dict(r) for r in src.execute(f"SELECT * FROM {table} ORDER BY rowid")]


def migrate(conn: db.Conn, legacy_db: Path, problems_dir: Path, user_id: int) -> dict:
    src = sqlite3.connect(f"file:{legacy_db.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    counts = {}
    try:
        problems = _rows(src, "problems")
        for p in problems:
            row = db.problem_from_row(p)
            if row["source"] == "manual":
                row["owner_id"] = user_id
            existing = db.get_problem(conn, row["slug"])
            if existing and existing.get("detail_fetched_at") and not row.get("detail_fetched_at"):
                continue  # keep the richer copy that's already there
            if row.get("detail_fetched_at") or row["source"] == "manual":
                db.upsert_problem_detail(conn, row)
            else:
                db.upsert_problem_summary(conn, row)
        counts["problems"] = len(problems)

        progress = _rows(src, "progress")
        files = 0
        for pr in progress:
            filename = Path(pr["file"]).name
            conn.execute(
                """INSERT INTO progress(user_id, slug, file, status, stage, attempts, pattern, started_at,
                       solved_at, updated_at, last_file_hash)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, pr["slug"], filename, pr["status"], pr["stage"], pr["attempts"], pr["pattern"],
                 pr["started_at"], pr["solved_at"], pr["updated_at"], pr["last_file_hash"]))
            path = problems_dir / filename
            if path.is_file():
                conn.execute(
                    "INSERT INTO files(user_id, slug, filename, content, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (user_id, pr["slug"], filename, path.read_text(encoding="utf-8", errors="replace"), db.now()))
                files += 1
        counts["progress"], counts["files"] = len(progress), files

        message_ids = {}
        messages = _rows(src, "messages")
        for m in messages:
            message_ids[m["id"]] = conn.insert(
                "INSERT INTO messages(user_id, slug, role, kind, text, api_content, stage, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, m["slug"], m["role"], m["kind"], m["text"], m["api_content"], m["stage"], m["created_at"]))
        counts["messages"] = len(messages)

        quizzes = _rows(src, "quizzes")
        for q in quizzes:
            conn.execute(
                "INSERT INTO quizzes(user_id, slug, message_id, payload, answers, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, q["slug"], message_ids[q["message_id"]], q["payload"], q["answers"], q["created_at"]))
        counts["quizzes"] = len(quizzes)

        slip_rows = _rows(src, "slips")
        for s in slip_rows:
            conn.execute("INSERT INTO slips(user_id, slug, kind, detail, source, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                         (user_id, s["slug"], s["kind"], s["detail"], s["source"], s["created_at"]))
        counts["slips"] = len(slip_rows)

        checks = _rows(src, "checks")
        for c in checks:
            conn.execute(
                "INSERT INTO checks(user_id, slug, passed, failed, errored, timed_out, result, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, c["slug"], c["passed"], c["failed"], c["errored"], c["timed_out"], c["result"],
                 c["created_at"]))
        counts["checks"] = len(checks)

        for s in _rows(src, "settings"):
            if s["key"] == "topic_tags":
                db.set_meta(conn, "topic_tags", s["value"])
            else:
                db.set_setting(conn, user_id, s["key"], json.loads(s["value"]))
    finally:
        src.close()
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.migrate_legacy")
    parser.add_argument("--username", required=True, help="the account that gets the data")
    parser.add_argument("--db", type=Path, default=LEGACY_DB)
    parser.add_argument("--problems", type=Path, default=LEGACY_PROBLEMS)
    args = parser.parse_args(argv)

    if not args.db.is_file():
        print(f"{args.db} not found.", file=sys.stderr)
        return 1
    print(f"Target: {'Postgres (DATABASE_URL)' if config.DATABASE_URL else config.DB_PATH}")
    db.init()
    with db.connect() as conn:
        user = auth.find_user(conn, args.username)
        if user is None:
            print(f"No account '{args.username}'. Create it first with python -m app.manage create-user.",
                  file=sys.stderr)
            return 1
        has = conn.execute("SELECT COUNT(*) AS n FROM progress WHERE user_id = ?", (user["id"],)).fetchone()["n"]
        if has:
            print(f"{user['username']} already has {has} problem(s) of practice data. Nothing copied.",
                  file=sys.stderr)
            return 1
        counts = migrate(conn, args.db, args.problems, user["id"])
    print(f"Copied into {user['username']}: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
