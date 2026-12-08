"""Leaderboard stats for everyone with an active account."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from . import db
from .rating import points


def week_start(today: date) -> str:
    """Monday of this week (UTC), as YYYY-MM-DD."""
    return (today - timedelta(days=today.weekday())).isoformat()


def streak(days: set[str], today: date) -> int:
    """Days in a row with any practice, ending today (or yesterday, so it isn't lost before you start today)."""
    d = today if today.isoformat() in days else today - timedelta(days=1)
    n = 0
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


def board(conn: db.Conn, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    week = week_start(today)
    users = conn.execute(
        "SELECT id, username FROM users WHERE disabled = 0 AND password_hash IS NOT NULL").fetchall()
    stats = {u["id"]: {
        "user_id": u["id"], "username": u["username"],
        "points": 0, "points_week": 0, "solved": 0, "solved_week": 0, "started": 0,
        "first_try": 0, "hardest": None, "checks": 0, "checks_week": 0,
        "messages": 0, "messages_week": 0, "streak": 0, "last_active": None,
    } for u in users}
    active: dict[int, set[str]] = defaultdict(set)
    hardest_points: dict[int, int] = defaultdict(int)

    for r in conn.execute(
            "SELECT pr.user_id, pr.status, pr.attempts, pr.solved_at, p.difficulty "
            "FROM progress pr JOIN problems p ON p.slug = pr.slug").fetchall():
        s = stats.get(r["user_id"])
        if s is None:
            continue
        s["started"] += 1
        if r["status"] != "solved":
            continue
        pts = points(r["difficulty"])
        s["solved"] += 1
        s["points"] += pts
        if r["attempts"] == 1:
            s["first_try"] += 1
        if r["difficulty"] and pts > hardest_points[r["user_id"]]:
            hardest_points[r["user_id"]] = pts
            s["hardest"] = r["difficulty"]  # Easy / Medium / Hard
        if r["solved_at"] and r["solved_at"][:10] >= week:
            s["solved_week"] += 1
            s["points_week"] += pts

    def per_day(sql: str, total_key: str, week_key: str) -> None:
        for r in conn.execute(sql).fetchall():
            s = stats.get(r["user_id"])
            if s is None:
                continue
            s[total_key] += r["n"]
            if r["day"] >= week:
                s[week_key] += r["n"]
            active[r["user_id"]].add(r["day"])

    per_day("SELECT user_id, substr(created_at, 1, 10) AS day, COUNT(*) AS n FROM checks "
            "GROUP BY user_id, substr(created_at, 1, 10)", "checks", "checks_week")
    # Messages the learner sent to the coach (chat, "Look at my code", check reviews, quiz answers).
    per_day("SELECT user_id, substr(created_at, 1, 10) AS day, COUNT(*) AS n FROM messages "
            "WHERE role = 'user' AND kind <> 'tool_result' "
            "GROUP BY user_id, substr(created_at, 1, 10)", "messages", "messages_week")

    for uid, s in stats.items():
        days = active.get(uid, set())
        s["streak"] = streak(days, today)
        s["last_active"] = max(days) if days else None

    rows = sorted(stats.values(), key=lambda s: (-s["points"], -s["solved"], s["username"]))
    return {"week_start": week, "today": today.isoformat(), "rows": rows}
