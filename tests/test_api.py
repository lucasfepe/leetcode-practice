"""API tests: accounts, invite links, sign-in, admin, per-user data and browser checks."""

import shutil
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from app import auth, coach, config, db, main, migrate_legacy
from app.leetcode import LeetCodeClient
from tests.conftest import ROOT, graphql_handler
from tests.harness_util import run_with_harness

H = {"X-Requested-With": "coach"}


@pytest.fixture
def app_client(fresh_db, monkeypatch):
    monkeypatch.setattr(main, "lc", lambda: LeetCodeClient(transport=httpx.MockTransport(graphql_handler)))
    monkeypatch.setattr(auth, "throttle", auth.Throttle())
    with TestClient(main.app, headers=H) as c:
        yield c


def make_user(username: str, admin: bool = False) -> str:
    """Create an account directly in the database; return its invite token."""
    with db.connect() as conn:
        user = auth.create_user(conn, username, f"{username}@example.com", admin)
        return auth.create_invite(conn, user["id"])


def signed_in(client: TestClient, username: str, admin: bool = False, password: str = "correct horse") -> TestClient:
    token = make_user(username, admin)
    r = client.post("/api/auth/invite/accept", json={"token": token, "password": password})
    assert r.status_code == 200, r.text
    return client


def new_client() -> TestClient:
    return TestClient(main.app, headers=H)


# ------------------------------------------------------------ auth

def test_health_is_public_and_the_rest_needs_sign_in(app_client):
    assert app_client.get("/api/health").status_code == 200
    assert "def main" in app_client.get("/api/harness").text
    for path in ("/api/practice", "/api/dashboard", "/api/auth/me", "/api/tags", "/api/admin/users"):
        assert app_client.get(path).status_code == 401, path


def test_changes_need_the_request_header(app_client):
    r = app_client.post("/api/auth/login", json={"username": "x", "password": "y"},
                        headers={"X-Requested-With": ""})
    assert r.status_code == 403


def test_invite_link_sets_password_once(app_client):
    token = make_user("ana")
    info = app_client.post("/api/auth/invite/check", json={"token": token}).json()
    assert info["username"] == "ana" and not info["has_password"]
    short = app_client.post("/api/auth/invite/accept", json={"token": token, "password": "short"})
    assert short.status_code == 400 and "8 characters" in short.json()["detail"]
    ok = app_client.post("/api/auth/invite/accept", json={"token": token, "password": "a good password"})
    assert ok.status_code == 200 and ok.json()["user"]["username"] == "ana"
    assert app_client.get("/api/auth/me").json()["user"]["has_password"] is True
    again = app_client.post("/api/auth/invite/accept", json={"token": token, "password": "another password"})
    assert again.status_code == 400


def test_login_logout_and_wrong_password(app_client):
    signed_in(app_client, "ben", password="ben's password")
    app_client.post("/api/auth/logout")
    assert app_client.get("/api/auth/me").status_code == 401
    bad = app_client.post("/api/auth/login", json={"username": "ben", "password": "nope nope"})
    assert bad.status_code == 401
    unknown = app_client.post("/api/auth/login", json={"username": "nobody", "password": "nope nope"})
    assert unknown.status_code == 401 and unknown.json()["detail"] == bad.json()["detail"]
    good = app_client.post("/api/auth/login", json={"username": "BEN@example.com", "password": "ben's password"})
    assert good.status_code == 200
    assert app_client.get("/api/auth/me").status_code == 200


def test_failed_sign_ins_are_throttled(app_client):
    signed_in(app_client, "cyd", password="cy password!")
    app_client.post("/api/auth/logout")
    for _ in range(10):
        app_client.post("/api/auth/login", json={"username": "cyd", "password": "wrong guess"})
    r = app_client.post("/api/auth/login", json={"username": "cyd", "password": "cy password!"})
    assert r.status_code == 429


def test_passwords_are_hashed():
    stored = auth.hash_password("hunter2hunter2")
    assert "hunter2" not in stored
    assert auth.verify_password("hunter2hunter2", stored)
    assert not auth.verify_password("hunter2hunter3", stored)
    assert not auth.verify_password("x", None)


# ------------------------------------------------------------ admin

def test_admin_creates_users_and_new_links(app_client):
    signed_in(app_client, "boss", admin=True)
    r = app_client.post("/api/admin/users", json={"username": "Dee", "email": "Dee@Example.com"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["username"] == "dee" and body["user"]["email"] == "dee@example.com"
    first = body["invite_token"]
    dup = app_client.post("/api/admin/users", json={"username": "dee", "email": "other@example.com"})
    assert dup.status_code == 400
    users = app_client.get("/api/admin/users").json()["users"]
    dee = next(u for u in users if u["username"] == "dee")
    assert dee["invite_pending"] and not dee["has_password"]

    second = app_client.post(f"/api/admin/users/{dee['id']}/invite").json()["invite_token"]
    learner = new_client()
    assert learner.post("/api/auth/invite/check", json={"token": first}).status_code == 400  # replaced
    assert learner.post("/api/auth/invite/accept", json={"token": second, "password": "dee's password"}).status_code == 200
    assert learner.get("/api/admin/users").status_code == 403

    # disabling signs them out
    assert app_client.patch(f"/api/admin/users/{dee['id']}", json={"disabled": True}).status_code == 200
    assert learner.get("/api/auth/me").status_code == 401
    me = app_client.get("/api/auth/me").json()["user"]
    assert app_client.patch(f"/api/admin/users/{me['id']}", json={"disabled": True}).status_code == 400


# ------------------------------------------------------------ per-user practice

def test_practice_data_is_per_user(app_client, tmp_path):
    a = signed_in(app_client, "amy")
    start = a.post("/api/practice/pair-sum/start")
    assert start.status_code == 200, start.text
    state = start.json()
    assert state["file_created"] and state["file"]["filename"] == "0001_pair_sum.py"
    assert "def hasPair" in state["file"]["content"]

    a.put("/api/practice/pair-sum/file", json={"content": "# amy's work\n"})
    assert a.get("/api/practice/pair-sum").json()["file"]["content"] == "# amy's work\n"

    b = signed_in(new_client(), "bob")
    assert b.get("/api/practice").json()["problems"] == []
    assert b.get("/api/practice/pair-sum").status_code == 404
    assert b.put("/api/practice/pair-sum/file", json={"content": "x"}).status_code == 404
    b_state = b.post("/api/practice/pair-sum/start").json()
    assert "def hasPair" in b_state["file"]["content"]  # a fresh file, not amy's
    assert a.get("/api/practice/pair-sum").json()["file"]["content"] == "# amy's work\n"
    assert b.get("/api/dashboard").json()["totals"]["started"] == 1


def test_browser_check_is_recorded(app_client, tmp_path):
    a = signed_in(app_client, "eve")
    src = a.post("/api/practice/pair-sum/start").json()["file"]["content"]
    run = run_with_harness(src, tmp_path)  # what the browser would post, built from real harness output
    events = run["asserts"] + [{"type": "done"}]
    r = a.post("/api/practice/pair-sum/check", json={"content": src, "events": events, "review": False})
    assert r.status_code == 200, r.text
    check = r.json()["last_check"]["result"]
    assert check["failed"] == 2 and not check["all_passed"]

    solved = src.replace("        pass", "        return any(x + y == target for i, x in enumerate(nums) "
                                        "for y in nums[i + 1:])")
    run = run_with_harness(solved, tmp_path)
    assert run["all_passed"], run
    r = a.post("/api/practice/pair-sum/check", json={"content": solved, "events": run["asserts"], "review": False})
    state = r.json()
    assert state["progress"]["status"] == "solved" and state["progress"]["attempts"] == 2
    assert state["file"]["content"] == src  # a check never overwrites the saved file; autosave does that


def test_timed_out_check_reports_the_running_line(app_client):
    a = signed_in(app_client, "fay")
    src = a.post("/api/practice/pair-sum/start").json()["file"]["content"]
    events = [{"type": "start", "line": 30}, {"type": "assert", "line": 30, "source": "assert x", "status": "passed"},
              {"type": "start", "line": 31}, {"type": "bogus"}, "not an event"]
    r = a.post("/api/practice/pair-sum/check", json={"content": src, "events": events, "timed_out": True,
                                                     "review": False})
    result = r.json()["last_check"]["result"]
    assert result["timed_out"] and result["running_line"] == 31 and not result["all_passed"]


def test_manual_problems_belong_to_their_author(app_client):
    a = signed_in(app_client, "gus")
    body = {"title": "Sum Two", "statement": "Add them.", "examples": "solve([1,2]) == 3", "method": "solve",
            "params": "nums"}
    assert a.post("/api/problems/manual", json=body).status_code == 200
    b = signed_in(new_client(), "hal")
    assert b.post("/api/problems/manual", json=body).status_code == 409
    assert b.post("/api/practice/custom-sum-two/start").status_code == 404



def test_manual_problem_cannot_take_over_a_leetcode_slug(app_client):
    a = signed_in(app_client, "kai")
    a.get("/api/problems")  # caches pair-sum from the (mock) LeetCode list
    body = {"title": "Pair Sum", "number": "1", "statement": "Mine.", "method": "solve", "params": "nums"}
    r = a.post("/api/problems/manual", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["problem"]["slug"] == "custom-pair-sum"
    assert r.json()["progress"]["file"] == "0001_pair_sum.py"
    with db.connect() as conn:
        assert db.get_problem(conn, "pair-sum")["source"] == "leetcode"
        # A later LeetCode list refresh doesn't overwrite a pasted problem either.
        db.upsert_problem_summary(conn, {"slug": "custom-pair-sum", "title": "Hijacked"})
        mine = db.get_problem(conn, "custom-pair-sum")
    assert mine["title"] == "Pair Sum" and mine["source"] == "manual"


def test_account_without_password_cannot_sign_in(app_client):
    make_user("lou")
    r = app_client.post("/api/auth/login", json={"username": "lou", "password": "anything at all"})
    assert r.status_code == 401


def test_failed_coach_call_does_not_count(app_client, monkeypatch):
    a = signed_in(app_client, "mia")
    a.post("/api/practice/pair-sum/start")

    def broken(*args, **kwargs):
        raise coach.CoachUnavailable("no key")
    monkeypatch.setattr(coach, "run_turn", broken)
    assert a.post("/api/practice/pair-sum/chat", json={"text": "hi"}).status_code == 503
    with db.connect() as conn:
        assert db.coach_requests_today(conn, auth.find_user(conn, "mia")["id"]) == 0

def test_coach_daily_limit(app_client, monkeypatch):
    a = signed_in(app_client, "ivy")
    a.post("/api/practice/pair-sum/start")
    monkeypatch.setattr(config, "COACH_DAILY_LIMIT", 1)
    with db.connect() as conn:
        uid = auth.find_user(conn, "ivy")["id"]
        db.count_coach_request(conn, uid)
    r = a.post("/api/practice/pair-sum/chat", json={"text": "hi"})
    assert r.status_code == 429


# ------------------------------------------------------------ legacy data

def test_old_database_is_refused(tmp_path):
    legacy = tmp_path / "coach.db"
    shutil.copy(ROOT / "data" / "coach.db", legacy)
    with pytest.raises(db.LegacyDatabase):
        db.init(legacy)


def test_migrate_legacy_copies_everything(fresh_db, tmp_path):
    legacy = ROOT / "data" / "coach.db"
    src = sqlite3.connect(legacy)
    expected = {t: src.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("progress", "messages", "quizzes", "slips", "checks")}
    src.close()
    make_user("lucas", admin=True)
    assert migrate_legacy.main(["--username", "lucas", "--db", str(legacy),
                                "--problems", str(ROOT / "problems")]) == 0
    with db.connect() as conn:
        uid = auth.find_user(conn, "lucas")["id"]
        for table, n in expected.items():
            got = conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = ?", (uid,)).fetchone()["n"]
            assert got == n, table
        files = conn.execute("SELECT COUNT(*) AS n FROM files WHERE user_id = ?", (uid,)).fetchone()["n"]
        assert files == expected["progress"]
    # running it again copies nothing
    assert migrate_legacy.main(["--username", "lucas", "--db", str(legacy),
                                "--problems", str(ROOT / "problems")]) == 1


def test_look_button_sends_a_look_turn(app_client, monkeypatch):
    a = signed_in(app_client, "lou")
    a.post("/api/practice/pair-sum/start")
    seen = []
    monkeypatch.setattr(coach, "run_turn", lambda conn, uid, p, pr, learner, display, kind: seen.append(
        (learner, display, kind)))
    assert a.post("/api/practice/pair-sum/chat", json={"look": True}).status_code == 200
    assert a.post("/api/practice/pair-sum/chat", json={"text": "is my loop right?", "look": True}).status_code == 200
    assert a.post("/api/practice/pair-sum/chat", json={"text": "  "}).status_code == 422
    assert seen[0][1:] == ("Look at my code", "look") and seen[0][0] == main.LOOK_TEXT
    assert seen[1][0].startswith(main.LOOK_TEXT) and seen[1][0].endswith("is my loop right?")
    assert seen[1][1:] == ("is my loop right?", "look")
