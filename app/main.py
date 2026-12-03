"""FastAPI app: JSON API under /api, React build served at /."""

import json
import re
from collections import Counter
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import coach, config, db, generator, runner, slips, suggest
from .leetcode import LeetCodeClient, LeetCodeError, PaidOnlyError, parse_slug_or_url

FALLBACK_TAGS = [
    {"name": n, "slug": re.sub(r"[^a-z0-9]+", "-", n.lower()).strip("-")}
    for n in ["Array", "String", "Hash Table", "Two Pointers", "Sliding Window", "Prefix Sum", "Binary Search",
              "Stack", "Queue", "Linked List", "Tree", "Greedy", "Dynamic Programming", "Sorting", "Math",
              "Matrix", "Heap (Priority Queue)", "Graph", "Backtracking", "Bit Manipulation"]
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    yield


app = FastAPI(title="LeetCode coach", lifespan=lifespan)


def lc() -> LeetCodeClient:
    return LeetCodeClient()


# ------------------------------------------------------------ helpers

def load_problem(conn, slug: str) -> dict:
    p = db.get_problem(conn, slug)
    if p is None:
        raise HTTPException(404, f"Unknown problem '{slug}'.")
    if p["source"] == "manual" and isinstance(p.get("meta"), dict):
        p.update({k: p["meta"].get(k) for k in ("method", "params", "examples_raw")})
    return p


def require_progress(conn, slug: str) -> dict:
    pr = db.get_progress(conn, slug)
    if pr is None:
        raise HTTPException(404, "Start this problem first.")
    return pr


def progress_map(conn) -> dict:
    return {r["slug"]: dict(r) for r in conn.execute("SELECT slug, status, stage, attempts FROM progress")}


def fetch_detail(conn, slug: str, refresh: bool = False) -> dict:
    """Problem detail from the cache, or from LeetCode (then cached)."""
    cached = db.get_problem(conn, slug)
    if cached and cached.get("detail_fetched_at") and not refresh:
        return cached
    if cached and cached["source"] == "manual":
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


def practice_state(conn, slug: str) -> dict:
    p = load_problem(conn, slug)
    pr = db.get_progress(conn, slug)
    msgs = []
    quizzes = {r["message_id"]: r for r in conn.execute("SELECT * FROM quizzes WHERE slug = ?", (slug,))}
    for r in conn.execute("SELECT id, role, kind, text, stage, created_at FROM messages WHERE slug = ? ORDER BY id",
                          (slug,)):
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
        for r in conn.execute("SELECT * FROM checks WHERE slug = ? ORDER BY id DESC LIMIT 1", (slug,))
    ]
    problem_slips = [dict(r) for r in conn.execute(
        "SELECT kind, detail, source, created_at FROM slips WHERE slug = ? ORDER BY id DESC", (slug,))]
    return {
        "problem": {k: v for k, v in p.items() if k != "content_html"},
        "progress": pr,
        "messages": msgs,
        "last_check": checks[0] if checks else None,
        "slips": problem_slips,
        "stages": coach.STAGES,
        "slip_kinds": slips.SLIP_KINDS,
    }


# ------------------------------------------------------------ status & lookups

@app.get("/api/health")
def health():
    return {"coach_available": bool(config.api_key()), "model": config.COACH_MODEL,
            "problems_dir": "problems/", "run_timeout": config.RUN_TIMEOUT}


@app.get("/api/tags")
def tags():
    with db.connect() as conn:
        cached = db.get_setting(conn, "topic_tags")
        if cached:
            return {"tags": cached, "source": "cache"}
        client = lc()
        try:
            fetched = client.topic_tags()
        except LeetCodeError as e:
            return {"tags": FALLBACK_TAGS, "source": "builtin", "error": str(e)}
        finally:
            client.close()
        db.set_setting(conn, "topic_tags", fetched)
        return {"tags": fetched, "source": "leetcode"}


@app.get("/api/problems")
def list_problems(difficulty: str | None = None, tag: str | None = None, search: str | None = None,
                  skip: int = 0, limit: int = 50):
    limit = max(1, min(limit, 100))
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
        status = progress_map(conn)
        hidden_paid = sum(q["paid_only"] for q in questions)
        questions = [{**q, "progress": status.get(q["slug"])} for q in questions if not q["paid_only"]]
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
        sql += " AND (title LIKE ? OR number = ?)"
        args += [f"%{search}%", search]
    total = conn.execute(f"SELECT COUNT(*) FROM ({sql})", args).fetchone()[0]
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
def fetch_problem(body: FetchIn):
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
        p = fetch_detail(conn, value, refresh=body.refresh)
        if p["paid_only"]:
            raise HTTPException(403, f"'{p['title']}' is paid-only, so it is skipped.")
        return {"problem": {k: v for k, v in p.items() if k != "content_html"},
                "progress": db.get_progress(conn, p["slug"])}


class ManualIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    number: str | None = Field(default=None, max_length=6)
    difficulty: str | None = None
    statement: str = Field(min_length=1, max_length=20000)
    examples: str = Field(default="", max_length=10000)
    method: str = Field(default="solve", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    params: str = Field(default="nums", max_length=200)
    tags: list[str] = []


@app.post("/api/problems/manual")
def manual_problem(body: ManualIn):
    if not re.fullmatch(r"\s*[A-Za-z_]\w*(\s*,\s*[A-Za-z_]\w*)*\s*", body.params or "x"):
        raise HTTPException(400, "Parameters must be names separated by commas, e.g. `nums, target`.")
    number = body.number.strip() if body.number and body.number.strip().isdigit() else None
    base = generator.snake_case(body.title).replace("_", "-")
    slug = base if number else f"custom-{base}"
    p = {
        "slug": slug, "number": number, "title": body.title.strip(), "difficulty": body.difficulty,
        "paid_only": False, "tags": [{"name": t, "slug": re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")}
                                     for t in body.tags if t.strip()],
        "statement": body.statement.strip(), "examples": [], "testcases": [], "constraints": None,
        "follow_up": None, "starter_code": None, "content_html": None, "source": "manual",
        "meta": {"method": body.method, "params": body.params.strip(), "examples_raw": body.examples.strip()},
    }
    with db.connect() as conn:
        existing = db.get_problem(conn, slug)
        if existing and existing["source"] == "leetcode" and existing.get("detail_fetched_at"):
            raise HTTPException(409, "That problem is already cached from LeetCode; pick it from the list.")
        db.upsert_problem_detail(conn, p)
    return start_practice(slug)


# ------------------------------------------------------------ practice

@app.get("/api/practice")
def my_problems():
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT pr.*, p.title, p.number, p.difficulty, p.tags FROM progress pr
               JOIN problems p ON p.slug = pr.slug ORDER BY pr.updated_at DESC""").fetchall()
        return {"problems": [{**dict(r), "tags": json.loads(r["tags"])} for r in rows]}


@app.post("/api/practice/{slug}/start")
def start_practice(slug: str):
    with db.connect() as conn:
        p = fetch_detail(conn, slug)
        p = load_problem(conn, p["slug"])
        if p["paid_only"]:
            raise HTTPException(403, f"'{p['title']}' is paid-only, so it is skipped.")
        path, created = generator.create_practice_file(p, config.PROBLEMS_DIR, config.TEMPLATE_PATH)
        rel = path.relative_to(config.ROOT).as_posix()
        db.ensure_progress(conn, p["slug"], rel)
    opened = generator.open_in_vscode(path)
    with db.connect() as conn:
        state = practice_state(conn, p["slug"])
    return {**state, "file_created": created, "opened_in_vscode": opened}


@app.post("/api/practice/{slug}/open")
def open_file(slug: str):
    with db.connect() as conn:
        pr = require_progress(conn, slug)
    path = runner.resolve_problem_file(pr["file"])
    return {"opened_in_vscode": generator.open_in_vscode(path)}


@app.get("/api/practice/{slug}")
def get_practice(slug: str):
    with db.connect() as conn:
        require_progress(conn, slug)
        return practice_state(conn, slug)


class ProgressIn(BaseModel):
    stage: int | None = Field(default=None, ge=1, le=6)
    status: str | None = Field(default=None, pattern="^(in_progress|solved)$")
    pattern: str | None = Field(default=None, max_length=80)


@app.patch("/api/practice/{slug}")
def update_practice(slug: str, body: ProgressIn):
    with db.connect() as conn:
        pr = require_progress(conn, slug)
        fields = body.model_dump(exclude_none=True)
        if fields.get("status") == "solved" and pr["status"] != "solved":
            fields["solved_at"] = db.now()
        if fields.get("status") == "in_progress":
            fields["solved_at"] = None
        db.update_progress(conn, slug, **fields)
        return practice_state(conn, slug)


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


def _coach_turn(conn, slug: str, learner_text: str, display: str, kind: str):
    p = load_problem(conn, slug)
    pr = require_progress(conn, slug)
    try:
        coach.run_turn(conn, p, pr, learner_text, display, kind)
    except coach.CoachUnavailable as e:
        raise HTTPException(503, str(e)) from e
    except coach.CoachError as e:
        raise HTTPException(502, str(e)) from e


@app.post("/api/practice/{slug}/chat")
def chat(slug: str, body: ChatIn):
    with db.connect() as conn:
        _coach_turn(conn, slug, body.text, body.text, "chat")
        return practice_state(conn, slug)


@app.post("/api/practice/{slug}/check")
def check_file(slug: str, review: bool = True):
    with db.connect() as conn:
        p = load_problem(conn, slug)
        pr = require_progress(conn, slug)
        try:
            path = runner.resolve_problem_file(pr["file"])
        except runner.NotAProblemFile as e:
            raise HTTPException(400, str(e)) from e
    code = path.read_text(encoding="utf-8", errors="replace")
    result = runner.run_file(path)  # outside the DB transaction: may take seconds

    return_type = ((p.get("meta") or {}).get("return") or {}).get("type") if p["source"] == "leetcode" else None
    found = slips.scan_code(code, return_type)
    result["slips"] = found
    coach_error = None
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO checks(slug, passed, failed, errored, timed_out, result, created_at) VALUES (?,?,?,?,?,?,?)",
            (slug, result["passed"], result["failed"], result["errored"], int(result["timed_out"]),
             json.dumps(result), db.now()))
        known = {(r["kind"], r["detail"]) for r in conn.execute(
            "SELECT kind, detail FROM slips WHERE slug = ? AND source = 'checker'", (slug,))}
        for s in found:
            detail = f"line {s['line']}: {s['detail']}"
            if (s["kind"], detail) not in known:
                db.add_slip(conn, slug, s["kind"], detail, "checker")
        fields = {"attempts": pr["attempts"] + 1}
        if result["all_passed"] and pr["status"] != "solved":
            fields.update(status="solved", solved_at=db.now())
        db.update_progress(conn, slug, **fields)
    if review:
        with db.connect() as conn:
            in_a_row = coach.failed_checks_in_a_row(conn, slug)
            text = coach.check_message(pr["file"], code, result, in_a_row)
            summary = (f"Checked my file: {result['passed']} passed, {result['failed']} failed"
                       + (f", {result['errored']} errors" if result["errored"] else "")
                       + (" (syntax error)" if result["syntax_error"] else "")
                       + (" (timed out)" if result["timed_out"] else ""))
            try:
                _coach_turn(conn, slug, text, summary, "check")
            except HTTPException as e:
                coach_error = e.detail
    with db.connect() as conn:
        return {**practice_state(conn, slug), "coach_error": coach_error}


class AnswerIn(BaseModel):
    question: int = Field(ge=0)
    option: int = Field(ge=0)


@app.post("/api/quiz/{quiz_id}/answer")
def answer_quiz(quiz_id: int, body: AnswerIn):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown quiz.")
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
def submit_quiz(quiz_id: int):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown quiz.")
        text = coach.quiz_answers_message(json.loads(row["payload"]), json.loads(row["answers"]))
        _coach_turn(conn, row["slug"], text, text, "quiz_answers")
        return practice_state(conn, row["slug"])


# ------------------------------------------------------------ progress & suggestions

@app.get("/api/dashboard")
def dashboard():
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT pr.status, pr.pattern, p.tags FROM progress pr JOIN problems p ON p.slug = pr.slug").fetchall()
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
        slip_rows = conn.execute("SELECT kind, COUNT(*) AS n FROM slips GROUP BY kind ORDER BY n DESC").fetchall()
        recent_slips = [dict(r) for r in conn.execute(
            "SELECT s.kind, s.detail, s.source, s.created_at, p.title FROM slips s "
            "JOIN problems p ON p.slug = s.slug ORDER BY s.id DESC LIMIT 15")]
        topics = sorted(started_by_topic, key=lambda t: (-solved_by_topic[t], -started_by_topic[t], t))
        return {
            "totals": {"started": len(rows), "solved": sum(r["status"] == "solved" for r in rows),
                       "checks": conn.execute("SELECT COUNT(*) FROM checks").fetchone()[0]},
            "topics": [{"topic": t, "solved": solved_by_topic[t], "started": started_by_topic[t]} for t in topics],
            "slips": [{"kind": r["kind"], "label": slips.SLIP_KINDS.get(r["kind"], r["kind"]), "count": r["n"]}
                      for r in slip_rows],
            "recent_slips": recent_slips,
            "patterns": [{"pattern": k, "count": v} for k, v in patterns.most_common()],
            "learned_patterns": db.get_setting(conn, "learned_patterns"),
        }


@app.get("/api/suggest")
def get_suggestions(refresh: bool = False):
    with db.connect() as conn:
        error = None
        catalog = conn.execute("SELECT COUNT(*) FROM problems WHERE source = 'leetcode'").fetchone()[0]
        if refresh or catalog < 150:
            client = lc()
            try:
                error = suggest.refresh_candidates(conn, client, db.get_setting(conn, "learned_patterns") or [])
            finally:
                client.close()
        return {"suggestions": suggest.suggest(conn), "error": error,
                "learned_patterns": db.get_setting(conn, "learned_patterns")}


class PatternsIn(BaseModel):
    patterns: list[str]


@app.put("/api/settings/learned_patterns")
def set_learned(body: PatternsIn):
    cleaned = [p.strip()[:80] for p in body.patterns if p.strip()]
    with db.connect() as conn:
        db.set_setting(conn, "learned_patterns", cleaned)
    return {"learned_patterns": cleaned, "known_patterns": list(suggest.PATTERN_TAGS)}


# ------------------------------------------------------------ frontend

if (config.FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found.")
    index = config.FRONTEND_DIST / "index.html"
    if index.is_file():
        return FileResponse(index)
    return HTMLResponse("<h1>Frontend not built</h1><p>Run start.ps1 / start.sh, or "
                        "<code>cd frontend; npm install; npm run build</code>.</p>", status_code=503)
