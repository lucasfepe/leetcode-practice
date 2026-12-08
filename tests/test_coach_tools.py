"""Offline checks for the coach plumbing (no API calls)."""

from types import SimpleNamespace

from app import auth, coach, db


def test_validate_quiz_needs_five_options():
    q = {"title": "t", "questions": [{"question": "?", "options": [{"text": "a", "explanation": "x"}] * 4,
                                       "correct_index": 0}]}
    assert "at least 5" in coach.validate_quiz(q)
    q["questions"][0]["options"] = [{"text": str(i), "explanation": "x"} for i in range(5)]
    assert coach.validate_quiz(q) is None
    q["questions"][0]["correct_index"] = 7
    assert "correct_index" in coach.validate_quiz(q)


def test_system_prompt_forbids_solution_code():
    rules = coach.RULES
    assert "ONE question" in rules
    assert "Never write solution code" in rules
    assert "kept part of the array" in rules
    assert "three failed attempts" in rules


class FakeBlock:
    def __init__(self, **data):
        self.__dict__.update(data)
        self.type = data["type"]

    def model_dump(self, **_):
        return {k: v for k, v in self.__dict__.items()}


class FakeClient:
    """Returns a tool call first, then a plain text answer."""

    def __init__(self):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})  # snapshot
        if len(self.calls) == 1:
            return SimpleNamespace(stop_reason="tool_use", content=[
                FakeBlock(type="text", text="Nice."),
                FakeBlock(type="tool_use", id="t1", name="set_stage", input={"stage": 2, "reason": "done"}),
                FakeBlock(type="tool_use", id="t2", name="log_slip", input={"kind": "java_syntax", "detail": "++"}),
            ])
        return SimpleNamespace(stop_reason="end_turn", content=[FakeBlock(type="text", text="What is write?")])


def test_run_turn_saves_messages_and_effects(fresh_db):
    with db.connect() as conn:
        uid = auth.create_user(conn, "learner", "l@example.com")["id"]
        db.upsert_problem_detail(conn, {"slug": "p", "number": "1", "title": "P", "statement": "s", "tags": []})
        db.create_file(conn, uid, "p", "0001_p.py", "class Solution: pass")
        pr = db.ensure_progress(conn, uid, "p", "0001_p.py")
        client = FakeClient()
        coach.run_turn(conn, uid, db.get_problem(conn, "p"), pr, "I did it", "I did it", client=client)
        rows = conn.execute("SELECT role, kind, text FROM messages ORDER BY id").fetchall()
        assert [(r["role"], r["kind"]) for r in rows] == [
            ("user", "chat"), ("assistant", "chat"), ("user", "tool_result"), ("assistant", "chat")]
        assert db.get_progress(conn, uid, "p")["stage"] == 2
        assert conn.execute("SELECT kind FROM slips").fetchone()["kind"] == "java_syntax"
        # the first request showed the coach the saved file
        assert "class Solution: pass" in client.calls[0]["messages"][-1]["content"][0]["text"]
        # second request replays the tool results right after the tool calls
        second = client.calls[1]["messages"]
        assert second[-1]["content"][0]["type"] == "tool_result"
        assert client.calls[0]["fallbacks"] == "default"


def test_failed_turn_saves_nothing(fresh_db):

    class Boom:
        beta = SimpleNamespace(messages=SimpleNamespace(
            create=lambda **k: SimpleNamespace(stop_reason="refusal", content=[])))

    with db.connect() as conn:
        uid = auth.create_user(conn, "learner", "l@example.com")["id"]
        db.upsert_problem_detail(conn, {"slug": "p", "number": "1", "title": "P", "statement": "s", "tags": []})
        pr = db.ensure_progress(conn, uid, "p", "0001_p.py")
        try:
            coach.run_turn(conn, uid, db.get_problem(conn, "p"), pr, "hi", "hi", client=Boom())
        except coach.CoachError:
            pass
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_look_always_sends_the_current_file(fresh_db):
    """A normal chat turn only resends the file when it changed; "Look at my code" always sends it."""
    with db.connect() as conn:
        uid = auth.create_user(conn, "looker", "k@example.com")["id"]
        db.upsert_problem_detail(conn, {"slug": "p", "number": "1", "title": "P", "statement": "s", "tags": []})
        db.create_file(conn, uid, "p", "0001_p.py", "class Solution: pass")
        problem = db.get_problem(conn, "p")
        coach.run_turn(conn, uid, problem, db.ensure_progress(conn, uid, "p", "0001_p.py"), "hi", "hi",
                       client=FakeClient())

        client = FakeClient()
        coach.run_turn(conn, uid, problem, db.get_progress(conn, uid, "p"), "again", "again", client=client)
        assert "class Solution: pass" not in client.calls[0]["messages"][-1]["content"][0]["text"]

        client = FakeClient()
        coach.run_turn(conn, uid, problem, db.get_progress(conn, uid, "p"), "look", "Look at my code",
                       kind="look", client=client)
        ctx = client.calls[0]["messages"][-1]["content"][0]["text"]
        assert "class Solution: pass" in ctx and "Look at my code" in ctx
        assert conn.execute("SELECT kind, text FROM messages WHERE role = 'user' ORDER BY id DESC "
                            "LIMIT 1 OFFSET 1").fetchone()["kind"] == "look"


def test_rules_keep_look_and_check_in_the_conversation():
    assert "# Looking at their code" in coach.RULES
    assert "ongoing conversation" in coach.RULES
    msg = coach.check_message("f.py", "x", {"asserts": [], "passed": 0, "failed": 0}, 1)
    assert "what we were just discussing" in msg


def test_rules_keep_complexity_for_the_learner():
    rules = coach.RULES
    assert "Never state the time or space complexity" in rules
    assert "remind them to fill in Time: and Space:" in rules
    assert "give the time and space complexity" not in rules
    assert '"Look at my code"' in rules and '"Check my file"' in rules
