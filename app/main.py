"""FastAPI app: JSON API under /api, React build served at /.

Every /api route except health, the harness and the sign-in routes needs a
signed-in user, and only ever reads or writes that user's own data.
"""

import json
import logging
import mimetypes
import re
from collections import Counter
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, coach, config, db, generator, leaderboard, runner, slips, suggest
from .auth import current_admin, current_user
from .leetcode import LeetCodeClient, LeetCodeError, PaidOnlyError, parse_slug_or_url
from .rating import with_rating

log = logging.getLogger("uvicorn.error")

FALLBACK_TAGS = [
    {"name": n, "slug": re.sub(r"[^a-z0-9]+", "-", n.lower()).strip("-")}
    for n in ["Array", "String", "Hash Table", "Two Pointers", "Sliding Window", "Prefix Sum", "Binary Search",
              "Stack", "Queue", "Linked List", "Tree", "Greedy", "Dynamic Programming", "Sorting", "Math",
              "Matrix", "Heap (Priority Queue)", "Graph", "Backtracking", "Bit Manipulation"]
]

MAX_FILE_CHARS = 100_000
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "coach"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    with db.connect() as conn:
        if auth.count_users(conn) == 0:
            log.warning("No accounts yet. Create the first admin with: "
                        "python -m app.manage create-user --admin --username NAME --email EMAIL")
    yield


app = FastAPI(title="LeetCode coach", lifespan=lifespan)


@app.middleware("http")
async def guard(request: Request, call_next):
    # Requests that change data must carry a header that a plain cross-site form can't send.
    if (request.url.path.startswith("/api/") and request.method not in SAFE_METHODS
            and request.headers.get(CSRF_HEADER) != CSRF_VALUE):
        return JSONResponse({"detail": "Missing request header."}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def lc() -> LeetCodeClient:
    return LeetCodeClient()


# ------------------------------------------------------------ helpers

def load_problem(conn, uid: int, slug: str) -> dict:
    p = db.get_problem(conn, slug)
    if p is None or (p.get("owner_id") is not None and p["owner_id"] != uid):
        raise HTTPException(404, f"Unknown problem '{slug}'.")
    if p["source"] == "manual" and isinstance(p.get("meta"), dict):
        p.update({k: p["meta"].get(k) for k in ("method", "params", "examples_raw")})
    return p


def require_progress(conn, uid: int, slug: str) -> dict:
    pr = db.get_progress(conn, uid, slug)
    if pr is None:
        raise HTTPException(404, "Start this problem first.")
    return pr


def progress_map(conn, uid: int) -> dict:
    return {r["slug"]: dict(r) for r in conn.execute(
        "SELECT slug, status, stage, attempts FROM progress WHERE user_id = ?", (uid,)).fetchall()}


def public_problem(p: dict) -> dict:
    return with_rating({k: v for k, v in p.items() if k not in ("content_html", "owner_id")})


def fetch_detail(conn, uid: int, slug: str, refresh: bool = False) -> dict:
    """Problem detail from the cache, or from LeetCode (then cached)."""
    cached = db.get_problem(conn, slug)
    if cached and cached["source"] == "manual":
        if cached.get("owner_id") is not None and cached["owner_id"] != uid:
            raise HTTPException(404, f"Unknown problem '{slug}'.")
        return cached
    if cached and cached.get("detail_fetched_at") and not refresh:
        return cached
    client = lc()
    try:
        detail = client.get_problem(slug)
    except PaidOnlyError as e:
        raise HTTPException(403, str(e)) from e
    except LeetCodeError as e:
        if cached and cached.get("detail_fetched_at"):
            return cached
        raise HTTPException(502, f"{e} You can paste the problem in manually instead.") from e
    finally:
        client.close()
    db.upsert_problem_detail(conn, detail)
    return db.get_problem(conn, slug)


def practice_state(conn, uid: int, slug: str) -> dict:
    p = load_problem(conn, uid, slug)
    pr = db.get_progress(conn, uid, slug)
    msgs = []
    quizzes = {r["message_id"]: r for r in conn.execute(
        "SELECT * FROM quizzes WHERE user_id = ? AND slug = ?", (uid, slug)).fetchall()}
    for r in conn.execute("SELECT id, role, kind, text, stage, created_at FROM messages "
                          "WHERE user_id = ? AND slug = ? ORDER BY id", (uid, slug)).fetchall():
        if r["kind"] == "tool_result":
            continue
        q = quizzes.get(r["id"])
        if r["role"] == "assistant" and not r["text"] and q is None:
            continue
        msgs.append({**dict(r), "quiz": ({"id": q["id"], "payload": json.loads(q["payload"]),
                                           "answers": json.loads(q["answers"])} if q else None)})
    checks = [
        {**{k: r[k] for k in ("id", "passed", "failed", "errored", "timed_out", "created_at")},
         "result": json.loads(r["result"])}
        for r in conn.execute("SELECT * FROM checks WHERE user_id = ? AND slug = ? ORDER BY id DESC LIMIT 1",
                              (uid, slug)).fetchall()
    ]
    problem_slips = [dict(r) for r in conn.execute(
        "SELECT kind, detail, source, created_at FROM slips WHERE user_id = ? AND slug = ? ORDER BY id DESC",
        (uid, slug)).fetchall()]
    return {
        "problem": public_problem(p),
        "progress": pr,
        "file": db.get_file(conn, uid, slug),
        "messages": msgs,
        "last_check": checks[0] if checks else None,
        "slips": problem_slips,
        "stages": coach.STAGES,
        "slip_kinds": slips.SLIP_KINDS,
    }


# ------------------------------------------------------------ status

@app.get("/api/health")
def health():
    # Render polls this, so it must not touch the database (Neon's free tier sleeps when idle).
    return {"coach_available": bool(config.api_key()), "model": config.COACH_MODEL,
            "run_timeout": config.RUN_TIMEOUT}


@app.get("/api/auth/status")
def auth_status():
    """Lets the sign-in page explain how to create the first account."""
    with db.connect() as conn:
        return {"has_users": auth.count_users(conn) > 0}


@app.get("/api/harness")
def harness():
    """The script the browser runs (in Pyodide) to check a practice file."""
    return PlainTextResponse(config.HARNESS_PATH.read_text(encoding="utf-8"))


# ------------------------------------------------------------ sign-in

def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(auth.COOKIE_NAME, token, max_age=config.SESSION_DAYS * 86400, httponly=True,
                        secure=config.COOKIE_SECURE, samesite="lax", path="/")


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=auth.MAX_PASSWORD)


@app.post("/api/auth/login")
def login(body: LoginIn, response: Response):
    # Throttled per account (username and email count together), not per IP: behind Render's
    # proxy the client IP comes from a header the client can forge.
    with db.connect() as conn:
        known = auth.find_user(conn, body.username)
        key = f"user:{known['id']}" if known else "name:" + body.username.strip().lower()
        if auth.throttle.blocked(key):
            raise HTTPException(429, "Too many failed sign-ins for this account. Wait 15 minutes and try again.")
        try:
            user = auth.login(conn, body.username, body.password)
        except auth.AuthError as e:
            auth.throttle.fail(key)
            raise HTTPException(401, str(e)) from e
        token = auth.create_session(conn, user["id"])
        user = auth.get_user(conn, user["id"])
    auth.throttle.reset(key)
    set_session_cookie(response, token)
    return {"user": auth.public_user(user)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(auth.COOKIE_NAME)
    if token:
        with db.connect() as conn:
            auth.delete_session(conn, token)
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {"user": auth.public_user(user)}


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class AcceptIn(TokenIn):
    password: str = Field(min_length=1, max_length=auth.MAX_PASSWORD)


# Invite tokens are 256 random bits, so guessing one isn't feasible; no throttle needed.
@app.post("/api/auth/invite/check")
def invite_check(body: TokenIn):
    with db.connect() as conn:
        try:
            return auth.invite_info(conn, body.token)
        except auth.AuthError as e:
            raise HTTPException(400, str(e)) from e


@app.post("/api/auth/invite/accept")
def invite_accept(body: AcceptIn, response: Response):
    with db.connect() as conn:
        try:
            user = auth.redeem_invite(conn, body.token, body.password)
        except auth.AuthError as e:
            raise HTTPException(400, str(e)) from e
        token = auth.create_session(conn, user["id"])
        user = auth.get_user(conn, user["id"])
    set_session_cookie(response, token)
    return {"user": auth.public_user(user)}


# ------------------------------------------------------------ admin

class NewUserIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    email: str = Field(min_length=3, max_length=254)
    is_admin: bool = False


class UserPatchIn(BaseModel):
    disabled: bool | None = None
    is_admin: bool | None = None


@app.get("/api/admin/users")
def admin_users(_admin: dict = Depends(current_admin)):
    with db.connect() as conn:
        users = [auth.public_user(dict(r)) for r in conn.execute("SELECT * FROM users ORDER BY id").fetchall()]
        stats = {r["user_id"]: dict(r) for r in conn.execute(
            "SELECT user_id, COUNT(*) AS started, SUM(CASE WHEN status = 'solved' THEN 1 ELSE 0 END) AS solved "
            "FROM progress GROUP BY user_id").fetchall()}
        pending = {r["user_id"] for r in conn.execute(
            "SELECT user_id, expires_at FROM invites WHERE used_at IS NULL").fetchall()
            if not auth._expired(r["expires_at"])}
    for u in users:
        s = stats.get(u["id"]) or {}
        u.update(started=int(s.get("started") or 0), solved=int(s.get("solved") or 0),
                 invite_pending=u["id"] in pending)
    return {"users": users, "invite_days": config.INVITE_DAYS}


@app.post("/api/admin/users")
def admin_create_user(body: NewUserIn, _admin: dict = Depends(current_admin)):
    with db.connect() as conn:
        try:
            user = auth.create_user(conn, body.username, body.email, body.is_admin)
        except auth.AuthError as e:
            raise HTTPException(400, str(e)) from e
        token = auth.create_invite(conn, user["id"])
    return {"user": auth.public_user(user), "invite_token": token, "invite_days": config.INVITE_DAYS}


@app.post("/api/admin/users/{user_id}/invite")
def admin_new_invite(user_id: int, _admin: dict = Depends(current_admin)):
    with db.connect() as conn:
        user = auth.get_user(conn, user_id)
        if user is None:
            raise HTTPException(404, "No such user.")
        if user["disabled"]:
            raise HTTPException(400, "Enable the account first.")
        token = auth.create_invite(conn, user_id)
    return {"user": auth.public_user(user), "invite_token": token, "invite_days": config.INVITE_DAYS}


@app.patch("/api/admin/users/{user_id}")
def admin_update_user(user_id: int, body: UserPatchIn, admin: dict = Depends(current_admin)):
    if user_id == admin["id"]:
        raise HTTPException(400, "You can't disable your own account or remove your own admin rights.")
    with db.connect() as conn:
        user = auth.get_user(conn, user_id)
        if user is None:
            raise HTTPException(404, "No such user.")
        if body.disabled is not None:
            conn.execute("UPDATE users SET disabled = ? WHERE id = ?", (int(body.disabled), user_id))
            if body.disabled:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                conn.execute("UPDATE invites SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                             (db.now(), user_id))
        if body.is_admin is not None:
            conn.execute("UPDATE users SET is_admin = ? WHERE id = ?", (int(body.is_admin), user_id))
        return {"user": auth.public_user(auth.get_user(conn, user_id))}


# ------------------------------------------------------------ lookups

@app.get("/api/tags")
def tags(_user: dict = Depends(current_user)):
    with db.connect() as conn:
        cached = db.get_meta(conn, "topic_tags")
        if cached:
            return {"tags": json.loads(cached), "source": "cache"}
        client = lc()
        try:
            fetched = client.topic_tags()
        except LeetCodeError as e:
            return {"tags": FALLBACK_TAGS, "source": "builtin", "error": str(e)}
        finally:
            client.close()
        db.set_meta(conn, "topic_tags", json.dumps(fetched))
        return {"tags": fetched, "source": "leetcode"}


@app.get("/api/problems")
def list_problems(difficulty: str | None = None, tag: str | None = None, search: str | None = None,
                  skip: int = 0, limit: int = 50, user: dict = Depends(current_user)):
    limit = max(1, min(limit, 100))
    skip = max(0, skip)
    with db.connect() as conn:
        error = None
        source = "leetcode"
        client = lc()
        try:
            result = client.list_problems(difficulty=difficulty, tags=[tag] if tag else None,
                                          search=search or None, limit=limit, skip=skip)
            for q in result["questions"]:
                db.upsert_problem_summary(conn, q)
            questions, total = result["questions"], result["total"]
        except LeetCodeError as e:
            error, source = str(e), "cache"
            questions, total = local_problem_list(conn, difficulty, tag, search, skip, limit)
        finally:
            client.close()
        status = progress_map(conn, user["id"])
        hidden_paid = sum(q["paid_only"] for q in questions)
        questions = [{**with_rating(q), "progress": status.get(q["slug"])} for q in questions if not q["paid_only"]]
        return {"source": source, "error": error, "total": total, "hidden_paid": hidden_paid,
                "questions": questions}


def local_problem_list(conn, difficulty, tag, search, skip, limit):
    sql = "SELECT * FROM problems WHERE source = 'leetcode'"
    args: list = []
    if difficulty:
        sql += " AND lower(difficulty) = lower(?)"
        args.append(difficulty)
    if tag:
        sql += " AND tags LIKE ?"
        args.append(f'%"slug": "{tag}"%')
    if search:
        sql += " AND (lower(title) LIKE lower(?) OR number = ?)"
        args += [f"%{search}%", search]
    total = conn.execute(f"SELECT COUNT(*) AS n FROM ({sql}) AS matching", args).fetchone()["n"]
    sql += " ORDER BY CAST(number AS INTEGER) LIMIT ? OFFSET ?"
    rows = conn.execute(sql, args + [limit, skip]).fetchall()
    out = []
    for r in rows:
        p = db.problem_from_row(r)
        out.append({k: p[k] for k in ("slug", "number", "title", "difficulty", "paid_only", "ac_rate", "tags")})
    return out, total


class FetchIn(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    refresh: bool = False


@app.post("/api/problems/fetch")
def fetch_problem(body: FetchIn, user: dict = Depends(current_user)):
    try:
        kind, value = parse_slug_or_url(body.query)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    with db.connect() as conn:
        if kind == "number":
            row = conn.execute("SELECT slug FROM problems WHERE number = ? AND source = 'leetcode'",
                               (value,)).fetchone()
            if row:
                value = row["slug"]
            else:
                client = lc()
                try:
                    found = client.find_by_number(value)
                except LeetCodeError as e:
                    raise HTTPException(502, f"{e} You can paste the problem in manually instead.") from e
                finally:
                    client.close()
                if not found:
                    raise HTTPException(404, f"No LeetCode problem number {value}.")
                if found["paid_only"]:
                    raise HTTPException(403, f"'{found['title']}' is paid-only, so it is skipped.")
                value = found["slug"]
        p = fetch_detail(conn, user["id"], value, refresh=body.refresh)
        if p["paid_only"]:
            raise HTTPException(403, f"'{p['title']}' is paid-only, so it is skipped.")
        return {"problem": public_problem(p), "progress": db.get_progress(conn, user["id"], p["slug"])}


class ManualIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    number: str | None = Field(default=None, max_length=6)
    difficulty: str | None = Field(default=None, max_length=10)
    statement: str = Field(min_length=1, max_length=20000)
    examples: str = Field(default="", max_length=10000)
    method: str = Field(default="solve", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=60)
    params: str = Field(default="nums", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=20)


@app.post("/api/problems/manual")
def manual_problem(body: ManualIn, user: dict = Depends(current_user)):
    if not re.fullmatch(r"\s*[A-Za-z_]\w*(\s*,\s*[A-Za-z_]\w*)*\s*", body.params or "x"):
        raise HTTPException(400, "Parameters must be names separated by commas, e.g. `nums, target`.")
    number = body.number.strip() if body.number and body.number.strip().isdigit() else None
    # Always custom-..., so a pasted problem can never take over a LeetCode slug.
    slug = "custom-" + generator.snake_case(body.title).replace("_", "-").removeprefix("custom-")
    p = {
        "slug": slug, "number": number, "title": body.title.strip(), "difficulty": body.difficulty,
        "paid_only": False, "tags": [{"name": t[:40], "slug": re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:40]}
                                     for t in body.tags if t.strip()],
        "statement": body.statement.strip(), "examples": [], "testcases": [], "constraints": None,
        "follow_up": None, "starter_code": None, "content_html": None, "source": "manual",
        "meta": {"method": body.method, "params": body.params.strip(), "examples_raw": body.examples.strip()},
        "owner_id": user["id"],
    }
    with db.connect() as conn:
        existing = db.get_problem(conn, slug)
        if existing and (existing["source"] != "manual" or existing.get("owner_id") != user["id"]):
            raise HTTPException(409, "Another learner already pasted a problem with that title. "
                                     "Give yours a slightly different title.")
        db.upsert_problem_detail(conn, p)
    return start_practice(slug, user)


# ------------------------------------------------------------ practice

@app.get("/api/practice")
def my_problems(user: dict = Depends(current_user)):
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT pr.*, p.title, p.number, p.difficulty, p.ac_rate, p.tags FROM progress pr
               JOIN problems p ON p.slug = pr.slug WHERE pr.user_id = ? ORDER BY pr.updated_at DESC""",
            (user["id"],)).fetchall()
        return {"problems": [with_rating({**dict(r), "tags": json.loads(r["tags"])}) for r in rows]}


@app.post("/api/practice/{slug}/start")
def start_practice(slug: str, user: dict = Depends(current_user)):
    uid = user["id"]
    with db.connect() as conn:
        p = fetch_detail(conn, uid, slug)
        p = load_problem(conn, uid, p["slug"])
        if p["paid_only"]:
            raise HTTPException(403, f"'{p['title']}' is paid-only, so it is skipped.")
        existing = db.get_file(conn, uid, p["slug"])
        if existing:
            filename, created = existing["filename"], False
        else:
            filename, content = generator.practice_file(p, config.TEMPLATE_PATH)
            created = db.create_file(conn, uid, p["slug"], filename, content)
        db.ensure_progress(conn, uid, p["slug"], filename)
        return {**practice_state(conn, uid, p["slug"]), "file_created": created}


@app.get("/api/practice/{slug}")
def get_practice(slug: str, user: dict = Depends(current_user)):
    with db.connect() as conn:
        require_progress(conn, user["id"], slug)
        return practice_state(conn, user["id"], slug)


class FileIn(BaseModel):
    content: str = Field(max_length=MAX_FILE_CHARS)


@app.put("/api/practice/{slug}/file")
def save_file(slug: str, body: FileIn, user: dict = Depends(current_user)):
    with db.connect() as conn:
        require_progress(conn, user["id"], slug)
        db.save_file(conn, user["id"], slug, body.content)
        return {"file": db.get_file(conn, user["id"], slug)}


class ProgressIn(BaseModel):
    stage: int | None = Field(default=None, ge=1, le=6)
    status: str | None = Field(default=None, pattern="^(in_progress|solved)$")
    pattern: str | None = Field(default=None, max_length=80)


@app.patch("/api/practice/{slug}")
def update_practice(slug: str, body: ProgressIn, user: dict = Depends(current_user)):
    uid = user["id"]
    with db.connect() as conn:
        pr = require_progress(conn, uid, slug)
        fields = body.model_dump(exclude_none=True)
        if fields.get("status") == "solved" and pr["status"] != "solved":
            fields["solved_at"] = db.now()
        if fields.get("status") == "in_progress":
            fields["solved_at"] = None
        db.update_progress(conn, uid, slug, **fields)
        return practice_state(conn, uid, slug)


class ChatIn(BaseModel):
    text: str = Field(default="", max_length=20000)
    look: bool = False  # the "Look at my code" button: always send the current file


LOOK_TEXT = "Look at my code now and tell me how it fits with what we were just discussing."
LOOK_DISPLAY = "Look at my code"


def _coach_turn(conn, uid: int, slug: str, learner_text: str, display: str, kind: str):
    p = load_problem(conn, uid, slug)
    pr = require_progress(conn, uid, slug)
    if not db.reserve_coach_request(uid, config.COACH_DAILY_LIMIT):
        raise HTTPException(429, f"You've used the coach {config.COACH_DAILY_LIMIT} times today, "
                                 "which is the daily limit. It resets at midnight UTC.")
    try:
        coach.run_turn(conn, uid, p, pr, learner_text, display, kind)
    except BaseException as e:
        db.release_coach_request(uid)  # failed calls don't count
        if isinstance(e, coach.CoachUnavailable):
            raise HTTPException(503, str(e)) from e
        if isinstance(e, coach.CoachError):
            raise HTTPException(502, str(e)) from e
        raise


@app.post("/api/practice/{slug}/chat")
def chat(slug: str, body: ChatIn, user: dict = Depends(current_user)):
    text = body.text.strip()
    if body.look:
        learner = f"{LOOK_TEXT}\n\n{text}" if text else LOOK_TEXT
        display, kind = text or LOOK_DISPLAY, "look"
    elif text:
        learner, display, kind = text, text, "chat"
    else:
        raise HTTPException(422, "The message is empty.")
    with db.connect() as conn:
        _coach_turn(conn, user["id"], slug, learner, display, kind)
        return practice_state(conn, user["id"], slug)


class CheckIn(BaseModel):
    content: str = Field(max_length=MAX_FILE_CHARS)
    events: list = Field(default_factory=list, max_length=runner.MAX_EVENTS)  # cleaned by runner
    stderr: str = Field(default="", max_length=20000)
    timed_out: bool = False
    review: bool = True


@app.post("/api/practice/{slug}/check")
def check_file(slug: str, body: CheckIn, user: dict = Depends(current_user)):
    """Record a check that ran in the browser, then (optionally) ask the coach to review it."""
    uid = user["id"]
    result = runner.summarize(body.events, body.stderr, body.timed_out, config.RUN_TIMEOUT)
    with db.connect() as conn:
        p = load_problem(conn, uid, slug)
        pr = require_progress(conn, uid, slug)
        # The file itself isn't saved here: the page saved it before the run, and a later
        # autosave may already be newer than this copy.
        return_type = ((p.get("meta") or {}).get("return") or {}).get("type") if p["source"] == "leetcode" else None
        found = slips.scan_code(body.content, return_type)
        result["slips"] = found
        conn.execute(
            "INSERT INTO checks(user_id, slug, passed, failed, errored, timed_out, result, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, slug, result["passed"], result["failed"], result["errored"], int(result["timed_out"]),
             json.dumps(result), db.now()))
        known = {(r["kind"], r["detail"]) for r in conn.execute(
            "SELECT kind, detail FROM slips WHERE user_id = ? AND slug = ? AND source = 'checker'",
            (uid, slug)).fetchall()}
        for s in found:
            detail = f"line {s['line']}: {s['detail']}"
            if (s["kind"], detail) not in known:
                db.add_slip(conn, uid, slug, s["kind"], detail, "checker")
        fields = {"attempts": pr["attempts"] + 1}
        if result["all_passed"] and pr["status"] != "solved":
            fields.update(status="solved", solved_at=db.now())
        db.update_progress(conn, uid, slug, **fields)
    coach_error = None
    if body.review:
        with db.connect() as conn:
            in_a_row = coach.failed_checks_in_a_row(conn, uid, slug)
            text = coach.check_message(pr["file"], body.content, result, in_a_row)
            summary = (f"Checked my file: {result['passed']} passed, {result['failed']} failed"
                       + (f", {result['errored']} errors" if result["errored"] else "")
                       + (" (syntax error)" if result["syntax_error"] else "")
                       + (" (timed out)" if result["timed_out"] else ""))
            try:
                _coach_turn(conn, uid, slug, text, summary, "check")
            except HTTPException as e:
                coach_error = e.detail
                conn.rollback()
    with db.connect() as conn:
        return {**practice_state(conn, uid, slug), "coach_error": coach_error}


class AnswerIn(BaseModel):
    question: int = Field(ge=0)
    option: int = Field(ge=0)


def _quiz(conn, uid: int, quiz_id: int) -> dict:
    row = conn.execute("SELECT * FROM quizzes WHERE id = ? AND user_id = ?", (quiz_id, uid)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown quiz.")
    return dict(row)


@app.post("/api/quiz/{quiz_id}/answer")
def answer_quiz(quiz_id: int, body: AnswerIn, user: dict = Depends(current_user)):
    with db.connect() as conn:
        row = _quiz(conn, user["id"], quiz_id)
        payload, answers = json.loads(row["payload"]), json.loads(row["answers"])
        questions = payload.get("questions", [])
        if body.question >= len(questions) or body.option >= len(questions[body.question]["options"]):
            raise HTTPException(400, "No such option.")
        if str(body.question) in answers:
            raise HTTPException(409, "You already answered that question.")
        answers[str(body.question)] = body.option
        conn.execute("UPDATE quizzes SET answers = ? WHERE id = ?", (json.dumps(answers), quiz_id))
        return {"answers": answers}


@app.post("/api/quiz/{quiz_id}/submit")
def submit_quiz(quiz_id: int, user: dict = Depends(current_user)):
    with db.connect() as conn:
        row = _quiz(conn, user["id"], quiz_id)
        text = coach.quiz_answers_message(json.loads(row["payload"]), json.loads(row["answers"]))
        _coach_turn(conn, user["id"], row["slug"], text, text, "quiz_answers")
        return practice_state(conn, user["id"], row["slug"])


# ------------------------------------------------------------ progress & suggestions

@app.get("/api/dashboard")
def dashboard(user: dict = Depends(current_user)):
    uid = user["id"]
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT pr.status, pr.pattern, p.tags FROM progress pr JOIN problems p ON p.slug = pr.slug "
            "WHERE pr.user_id = ?", (uid,)).fetchall()
        solved_by_topic: Counter = Counter()
        started_by_topic: Counter = Counter()
        patterns: Counter = Counter()
        for r in rows:
            for t in json.loads(r["tags"]):
                started_by_topic[t["name"]] += 1
                if r["status"] == "solved":
                    solved_by_topic[t["name"]] += 1
            if r["pattern"] and r["status"] == "solved":
                patterns[r["pattern"]] += 1
        slip_rows = conn.execute("SELECT kind, COUNT(*) AS n FROM slips WHERE user_id = ? "
                                 "GROUP BY kind ORDER BY n DESC", (uid,)).fetchall()
        recent_slips = [dict(r) for r in conn.execute(
            "SELECT s.kind, s.detail, s.source, s.created_at, p.title FROM slips s "
            "JOIN problems p ON p.slug = s.slug WHERE s.user_id = ? ORDER BY s.id DESC LIMIT 15", (uid,)).fetchall()]
        topics = sorted(started_by_topic, key=lambda t: (-solved_by_topic[t], -started_by_topic[t], t))
        return {
            "totals": {"started": len(rows), "solved": sum(r["status"] == "solved" for r in rows),
                       "checks": conn.execute("SELECT COUNT(*) AS n FROM checks WHERE user_id = ?",
                                              (uid,)).fetchone()["n"]},
            "topics": [{"topic": t, "solved": solved_by_topic[t], "started": started_by_topic[t]} for t in topics],
            "slips": [{"kind": r["kind"], "label": slips.SLIP_KINDS.get(r["kind"], r["kind"]), "count": r["n"]}
                      for r in slip_rows],
            "recent_slips": recent_slips,
            "patterns": [{"pattern": k, "count": v} for k, v in patterns.most_common()],
            "learned_patterns": db.get_setting(conn, uid, "learned_patterns"),
        }


@app.get("/api/leaderboard")
def get_leaderboard(user: dict = Depends(current_user)):
    with db.connect() as conn:
        return {**leaderboard.board(conn), "me": user["id"]}


@app.get("/api/suggest")
def get_suggestions(refresh: bool = False, user: dict = Depends(current_user)):
    uid = user["id"]
    with db.connect() as conn:
        error = None
        catalog = conn.execute("SELECT COUNT(*) AS n FROM problems WHERE source = 'leetcode'").fetchone()["n"]
        if refresh or catalog < 150:
            client = lc()
            try:
                error = suggest.refresh_candidates(conn, client, db.get_setting(conn, uid, "learned_patterns") or [])
            finally:
                client.close()
        return {"suggestions": [with_rating(x) for x in suggest.suggest(conn, uid)], "error": error,
                "learned_patterns": db.get_setting(conn, uid, "learned_patterns")}


class PatternsIn(BaseModel):
    patterns: list[str] = Field(max_length=50)


@app.put("/api/settings/learned_patterns")
def set_learned(body: PatternsIn, user: dict = Depends(current_user)):
    cleaned = [p.strip()[:80] for p in body.patterns if p.strip()]
    with db.connect() as conn:
        db.set_setting(conn, user["id"], "learned_patterns", cleaned)
    return {"learned_patterns": cleaned, "known_patterns": list(suggest.PATTERN_TAGS)}


# ------------------------------------------------------------ frontend

# Pyodide's module scripts must be served as JavaScript, and its WebAssembly as application/wasm.
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")

if (config.FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")
if (config.FRONTEND_DIST / "pyodide").is_dir():
    app.mount("/pyodide", StaticFiles(directory=config.FRONTEND_DIST / "pyodide"), name="pyodide")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found.")
    index = config.FRONTEND_DIST / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return HTMLResponse("<h1>Frontend not built</h1><p>Run start.ps1 / start.sh, or "
                        "<code>cd frontend; npm install; npm run build</code>.</p>", status_code=503)
