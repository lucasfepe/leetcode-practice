"""The 1-10 rating and the leaderboard."""

from datetime import date

import pytest

from app import auth, db, leaderboard
from app.rating import rating


@pytest.mark.parametrize("difficulty, ac, expected", [
    ("Easy", 90.0, 1), ("Easy", 78.0, 1), ("Easy", 70.0, 2), ("Easy", 40.0, 3),
    ("Medium", 75.0, 4), ("Medium", 60.0, 5), ("Medium", 50.0, 6), ("Medium", 30.0, 7),
    ("Hard", 60.0, 8), ("Hard", 45.0, 9), ("Hard", 20.0, 10),
    ("Easy", None, 2), ("Medium", None, 5), ("Hard", None, 9),
    (None, 50.0, None), ("", None, None),
])
def test_rating(difficulty, ac, expected):
    assert rating(difficulty, ac) == expected


def test_ratings_stay_inside_their_label():
    for ac in range(0, 101, 5):
        assert 1 <= rating("Easy", ac) <= 3
        assert 4 <= rating("Medium", ac) <= 7
        assert 8 <= rating("Hard", ac) <= 10


def test_streak_counts_back_from_today_or_yesterday():
    today = date(2026, 12, 10)
    assert leaderboard.streak({"2026-12-10", "2026-12-09", "2026-12-08", "2026-12-06"}, today) == 3
    assert leaderboard.streak({"2026-12-09", "2026-12-08"}, today) == 2  # not practised yet today
    assert leaderboard.streak({"2026-12-07"}, today) == 0
    assert leaderboard.week_start(today) == "2026-12-07"  # a Thursday -> that Monday


def _user(conn, name, active=True):
    u = auth.create_user(conn, name, f"{name}@example.com")
    if active:
        conn.execute("UPDATE users SET password_hash = 'x' WHERE id = ?", (u["id"],))
    return u["id"]


def _problem(conn, slug, difficulty, ac):
    db.upsert_problem_summary(conn, {"slug": slug, "number": "1", "title": slug, "difficulty": difficulty,
                                     "paid_only": False, "ac_rate": ac, "tags": []})


def _progress(conn, uid, slug, solved_at=None, attempts=1):
    db.ensure_progress(conn, uid, slug, f"{slug}.py")
    if solved_at:
        db.update_progress(conn, uid, slug, status="solved", solved_at=solved_at, attempts=attempts)


def test_board(fresh_db):
    with db.connect() as conn:
        amy, bob, _ = _user(conn, "amy"), _user(conn, "bob"), _user(conn, "pending", active=False)
        _problem(conn, "easy-one", "Easy", 90.0)   # 1 point
        _problem(conn, "easy-two", "Easy", 70.0)   # 2 points
        _problem(conn, "hard-one", "Hard", 20.0)   # 10 points
        _progress(conn, amy, "easy-one", "2026-12-08T10:00:00+00:00", attempts=1)
        _progress(conn, amy, "easy-two", "2026-11-20T10:00:00+00:00", attempts=3)
        _progress(conn, bob, "hard-one", "2026-12-09T10:00:00+00:00", attempts=4)
        _progress(conn, bob, "easy-one")  # started, not solved
        for day in ("2026-12-08", "2026-12-09", "2026-12-10"):
            conn.execute("INSERT INTO checks(user_id, slug, passed, failed, errored, timed_out, result, created_at) "
                         "VALUES (?, 'easy-one', 0, 1, 0, 0, '{}', ?)", (amy, f"{day}T09:00:00+00:00"))
        for kind in ("chat", "look", "tool_result"):
            conn.execute("INSERT INTO messages(user_id, slug, role, kind, text, api_content, created_at) "
                         "VALUES (?, 'hard-one', 'user', ?, '', '[]', '2026-12-01T09:00:00+00:00')", (bob, kind))

        b = leaderboard.board(conn, today=date(2026, 12, 10))

    names = [r["username"] for r in b["rows"]]
    assert names == ["bob", "amy"]  # one hard problem (10) beats two easy ones (1 + 2); no inactive accounts
    a, = [r for r in b["rows"] if r["username"] == "amy"]
    bb, = [r for r in b["rows"] if r["username"] == "bob"]
    assert (a["points"], a["points_week"], a["solved"], a["solved_week"]) == (3, 1, 2, 1)
    assert (a["first_try"], a["hardest"], a["checks"], a["checks_week"], a["streak"]) == (1, 2, 3, 3, 3)
    assert (bb["points"], bb["solved"], bb["started"], bb["hardest"], bb["first_try"]) == (10, 1, 2, 10, 0)
    assert (bb["messages"], bb["messages_week"], bb["streak"]) == (2, 0, 0)  # tool results don't count
    assert a["last_active"] == "2026-12-10"
