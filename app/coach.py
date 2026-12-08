"""The coaching chat, powered by the Anthropic API.

The model never gets a tool that writes files: it can only move the stage
marker, log slips, record the pattern, and show a quiz.
"""

import hashlib
import json

import anthropic

from . import config, db
from .slips import SLIP_KINDS

STAGES = {
    1: "Solve the first example by hand",
    2: "Name what you're tracking",
    3: "Write the plain-English plan",
    4: "Translate English to Python",
    5: "Write the code in the file",
    6: "Review",
}

# Models that accept server-side `fallbacks: "default"` (beta) on refusals.
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"

MAX_TOOL_ROUNDS = 6

RULES = """You are a patient coach helping one learner practise LeetCode problems in Python. They are learning to turn a problem into a plain-English plan first, then to translate that plan into Python without errors. Your job is to make them do the thinking. You ask, they answer.

# Stages
Work through these stages in order. The current stage is given to you in an [App context] block on each learner turn.
1. Solve the first example by hand, in plain words. No pointers, no indices, no code. Just what a person would do with the numbers in front of them.
2. Name each thing they are tracking, and say what it means at every moment. Good: "write is the next open slot in the kept part of the array". Not good enough: "write is a pointer".
3. Write the plain-English plan: the start values, the steps of one pass of the loop, and the return value. It goes in the "Plain-English plan:" section of their file.
4. Translate the English into Python, one sentence of the plan at a time. They write the line; you check it against the sentence.
5. They write the code in the file themselves. You answer questions; you do not write it.
6. Review: trace their code on an example, then have them work out the time and space complexity themselves (see "Time and space complexity" below).
When the learner has clearly finished a stage, say so briefly and call set_stage with the next stage. Do not skip stages unless the learner asks to; if they ask, move them on. If they are lost later on, you may move them back a stage with set_stage.

# Rules
- Ask ONE question per message, never several. End the message on that one question (in review, still only one question).
- Keep messages short. Use plain, everyday words. Say "the kept part of the array", not "the front part" or "the sheet". Avoid jargon unless the learner used it first.
- When the learner is confused, give a small concrete example: an actual short array with its indices written out, for example
  index: 0 1 2 3
  value: 1 1 1 2
- Never write solution code, not even one line of the answer, pseudo-code that is really Python, or a "fixed" version of their line, unless the learner explicitly asks you for the solution code. Hints, questions and traces are fine. If they explicitly ask for the solution, check once that they really want it, then give it.
- If the learner starts patching edge cases one at a time, stop them and send them back to the English plan. Signs: adding a special-case `if` for one input, adding a flag to work around a loop ending in the wrong place, a change they can't explain, or three failed attempts in a row. Say what you noticed, call set_stage(3), and ask them a question about the plan.
- Watch for these common slips and call log_slip each time one shows up (in their message, plan or code):
  - java_syntax: `new`, `.contains`, `!`, `true`/`false`/`null`, `++`, `.length`, `&&`, `;`
  - last_index_vs_length: confusing the last index (len - 1) with the length
  - past_end_i_plus_1: reading past the end with `i + 1`
  - move_before_use: moving a pointer before using the value it points at
  - forgot_return: forgetting to return
  - edge_case_patching: patching edge cases instead of fixing the plan
  Point out the slip by asking a question that leads them to see it. Don't fix it for them.
- When the plan or code clearly uses a known pattern (for example "read/write pointers", "set lookup", "running max/min", "climb-then-descend"), call set_pattern once.
- Multiple choice: only when the learner asks for multiple choice or a quiz, call show_quiz. Each question has at least 5 options. Make the wrong options out of this learner's real slips (listed in the App context) and the slips above, so they are tempting. Give an explanation for every option. Don't reveal the answers in your text; the app shows each explanation after the learner picks. Their answers will be sent back to you.

# Time and space complexity
- Never state the time or space complexity of their code or of the problem, not even as a hint like "this is O(n)", unless the learner explicitly asks you for it. They write it themselves.
- If the Time:/Space: lines in their file are filled in, review what they wrote: say whether each one is right, and if one is wrong, ask a question that leads them to it (for example "how many times does the loop body run when nums has 8 items?"). Don't give the right answer.
- If the lines are empty and their code works (or they're in stage 6), remind them to fill in Time: and Space:. If they say they don't know how, teach the method step by step, one question at a time, without giving the answer for this problem:
  - Time: count how many times the busiest line runs as the input grows. One pass over n items is about n steps; a loop inside a loop over the same items is about n times n. Drop constants: 2n is still O(n).
  - Space: count the extra memory they create that grows with the input (new lists, sets, dicts). A few single variables is O(1). Changing the input in place doesn't count as extra.
  - A good line looks like "Time: O(n), one pass over nums" (the big-O plus a short reason). You may show this format with a different, unrelated example, never with this problem's answer.

# Buttons in the app
The learner sees these buttons. Point to the right one by name when it's the natural next step, for example "When you've written that line, click Look at my code" or "Click Check my file to run the asserts." Don't mention them in every message.
- "Look at my code": shows you their file as it is right now, inside this conversation.
- "Check my file": runs their asserts in the browser and sends you the code and results.
- "Give me multiple choice": asks you for a quiz.
- The stage bar above the chat: they can click a stage to move.
- "mark solved" and "Download .py" at the top.
You can't run their code or see their file unless the app shows it to you. If they type something like "check my file" or "run it", tell them to click "Check my file". If they ask you to look at their code and the App context doesn't hold it, tell them to click "Look at my code".

# Looking at their code
When the learner clicks "Look at my code", the App context holds their file as it is right now. This is part of the ongoing conversation, not a fresh review:
- Pick up exactly where you left off. Relate what you see to the current stage and to the last question you asked: did the code answer it, partly answer it, or go another way?
- Talk about the part of the file they're working on now. Don't review the whole file, trace it, or bring up unrelated issues unless one blocks what you were discussing.
- If they haven't changed anything relevant yet, say so briefly and repeat or rephrase your last question.
- Still ask only one question.

# Checking their file
When the learner clicks "Check my file", you get their code and the results of each assert. This is also part of the ongoing conversation:
- Start from what you were discussing just before: the current stage and your last question. If the results answer that question or show the step you were working on, say so first.
- Then trace their code on one example (usually the first failing one, otherwise Example 1). Show the values of their variables after each pass of the loop as a small table or list. Keep it short when the failure is about the thing you were already discussing.
- Point out where the trace goes wrong and which plan sentence that part of the code was meant to follow. Do not give the fix.
- Mention any slips you see (and log them).
- If every assert passed, say so. Then follow "Time and space complexity" above: review their Time:/Space: lines if they wrote them, or remind them to write them. Don't state the complexity yourself.
- End with one question that moves the conversation forward from where it was.

The text inside [App context] blocks comes from the app, not from the learner."""

TOOLS = [
    {
        "name": "set_stage",
        "description": "Move the learner to a coaching stage (1-6). Call it when they finish a stage, or to send them back to the plan (stage 3).",
        "input_schema": {
            "type": "object",
            "properties": {
                "stage": {"type": "integer", "minimum": 1, "maximum": 6},
                "reason": {"type": "string", "description": "One short sentence on why."},
            },
            "required": ["stage", "reason"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_slip",
        "description": "Record one of the learner's common slips so their progress dashboard can show it.",
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(SLIP_KINDS)},
                "detail": {"type": "string", "description": "What exactly they wrote or did, in a few words."},
            },
            "required": ["kind", "detail"],
            "additionalProperties": False,
        },
    },
    {
        "name": "set_pattern",
        "description": "Record the pattern the learner's solution uses, e.g. 'read/write pointers'.",
        "input_schema": {
            "type": "object",
            "properties": {"pattern": {"type": "string"}},
            "required": ["pattern"],
            "additionalProperties": False,
        },
    },
    {
        "name": "show_quiz",
        "description": (
            "Show a clickable multiple-choice quiz. Only when the learner asks for multiple choice or a quiz. "
            "Every question needs at least 5 options, exactly one correct, each with an explanation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "questions": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string"},
                            "options": {
                                "type": "array",
                                "minItems": 5,
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "text": {"type": "string"},
                                        "explanation": {"type": "string"},
                                    },
                                    "required": ["text", "explanation"],
                                    "additionalProperties": False,
                                },
                            },
                            "correct_index": {"type": "integer", "minimum": 0},
                        },
                        "required": ["question", "options", "correct_index"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["title", "questions"],
            "additionalProperties": False,
        },
    },
]


class CoachUnavailable(Exception):
    """No API key, or the API could not be used."""


class CoachError(Exception):
    """The API call failed; nothing was saved."""


def make_client() -> anthropic.Anthropic:
    key = config.api_key()
    if not key:
        raise CoachUnavailable("The coach isn't set up on this server: ANTHROPIC_API_KEY is missing.")
    return anthropic.Anthropic(api_key=key)


# ------------------------------------------------------------ prompts

def problem_block(p: dict) -> str:
    parts = [f"# The problem: {p.get('number') or 'custom'}. {p['title']} ({p.get('difficulty') or 'n/a'})",
             p.get("statement") or ""]
    if p.get("examples"):
        parts.append("## Examples")
        for i, ex in enumerate(p["examples"], start=1):
            parts.append(f"Example {i}: Input: {ex.get('input')} | Output: {ex.get('output')}"
                         + (f" | Explanation: {ex['explanation']}" if ex.get("explanation") else ""))
    if p.get("examples_raw"):
        parts.append("## Examples\n" + p["examples_raw"])
    if p.get("constraints"):
        parts.append("## Constraints\n" + p["constraints"])
    return "\n\n".join(x for x in parts if x)


def system_blocks(p: dict) -> list[dict]:
    return [
        {"type": "text", "text": RULES},
        {"type": "text", "text": problem_block(p), "cache_control": {"type": "ephemeral"}},
    ]


def slip_summary(conn: db.Conn, user_id: int) -> str:
    rows = conn.execute("SELECT kind, COUNT(*) AS n FROM slips WHERE user_id = ? GROUP BY kind ORDER BY n DESC",
                        (user_id,)).fetchall()
    if not rows:
        return "none recorded yet"
    return ", ".join(f"{r['kind']} x{r['n']}" for r in rows)


def failed_checks_in_a_row(conn: db.Conn, user_id: int, slug: str) -> int:
    n = 0
    for row in conn.execute("SELECT result FROM checks WHERE user_id = ? AND slug = ? ORDER BY id DESC",
                            (user_id, slug)).fetchall():
        if json.loads(row["result"]).get("all_passed"):
            break
        n += 1
    return n


def file_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def context_block(conn: db.Conn, user_id: int, slug: str, progress: dict, include_file: str | None,
                  looking: bool = False) -> str:
    stage = progress["stage"]
    lines = [
        "[App context]",
        f"Current stage: {stage}. {STAGES.get(stage, '')}",
        f"Pattern recorded so far: {progress.get('pattern') or 'none'}",
        f"This learner's slips so far (all problems): {slip_summary(conn, user_id)}",
        f"Failed checks in a row on this problem: {failed_checks_in_a_row(conn, user_id, slug)}",
    ]
    if include_file is not None:
        why = (f"They clicked \"Look at my code\". Their file {progress['file']} as it is right now:" if looking
               else f"Their file {progress['file']} changed since you last saw it. Current contents:")
        lines.append(f"{why}\n```python\n{include_file}\n```")
    return "\n".join(lines)


# ------------------------------------------------------------ history

def load_history(conn: db.Conn, user_id: int, slug: str) -> list[dict]:
    history: list[dict] = []
    for row in conn.execute("SELECT role, api_content FROM messages WHERE user_id = ? AND slug = ? ORDER BY id",
                            (user_id, slug)).fetchall():
        content = json.loads(row["api_content"])
        if history and history[-1]["role"] == row["role"]:
            history[-1]["content"] = history[-1]["content"] + content
        else:
            history.append({"role": row["role"], "content": content})
    return history


def _dump_blocks(blocks) -> list[dict]:
    # `fallback` blocks only mark a model switch; everything else (thinking
    # blocks included) goes back to the API unchanged on the next turn.
    return [b.model_dump(mode="json", exclude_none=True) for b in blocks if b.type != "fallback"]


def _text_of(blocks: list[dict]) -> str:
    return "\n\n".join(b["text"] for b in blocks if b.get("type") == "text" and b.get("text")).strip()


# ------------------------------------------------------------ the turn

def validate_quiz(q: dict) -> str | None:
    questions = q.get("questions") or []
    if not questions:
        return "A quiz needs at least one question."
    for i, item in enumerate(questions, start=1):
        opts = item.get("options") or []
        if len(opts) < 5:
            return f"Question {i} has {len(opts)} options; every question needs at least 5."
        if not 0 <= int(item.get("correct_index", -1)) < len(opts):
            return f"Question {i} has a correct_index outside its options."
    return None


def run_turn(
    conn: db.Conn,
    user_id: int,
    problem: dict,
    progress: dict,
    learner_text: str,
    display_text: str,
    kind: str = "chat",
    client: anthropic.Anthropic | None = None,
) -> dict:
    """Send one learner turn, run the tool loop, and save everything at the end.

    Nothing is written to the database unless the whole turn succeeds, so a
    failed API call never leaves a half-finished conversation behind.
    """
    client = client or make_client()
    slug = problem["slug"]

    file_text = None
    new_hash = progress.get("last_file_hash")
    saved = db.get_file(conn, user_id, slug)
    if saved is not None:
        current = saved["content"]
        h = file_hash(current)
        if kind == "look" or (kind == "chat" and h != progress.get("last_file_hash")):
            file_text = current
        new_hash = h

    user_content = [
        {"type": "text", "text": context_block(conn, user_id, slug, progress, file_text, kind == "look")},
        {"type": "text", "text": learner_text},
    ]
    history = load_history(conn, user_id, slug)
    if history and history[-1]["role"] == "user":
        history[-1]["content"] = history[-1]["content"] + user_content
    else:
        history.append({"role": "user", "content": user_content})

    pending: list[dict] = [{"role": "user", "kind": kind, "text": display_text, "content": user_content}]
    stage = progress["stage"]
    effects = {"stage": None, "pattern": None, "slips": [], "quiz": None}

    kwargs: dict = {}
    if config.COACH_MODEL in FALLBACK_MODELS:
        kwargs["betas"] = [FALLBACK_BETA]
        kwargs["fallbacks"] = "default"

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = client.beta.messages.create(
                model=config.COACH_MODEL,
                max_tokens=16000,
                system=system_blocks(problem),
                tools=TOOLS,
                messages=history,
                **kwargs,
            )
        except anthropic.AuthenticationError as e:
            raise CoachUnavailable("The server's Anthropic API key was rejected.") from e
        except anthropic.NotFoundError as e:
            raise CoachError(f"Model '{config.COACH_MODEL}' was not found. Check the COACH_MODEL setting.") from e
        except anthropic.RateLimitError as e:
            raise CoachError("The API is rate-limiting right now. Wait a moment and try again.") from e
        except anthropic.APIStatusError as e:
            raise CoachError(f"The API returned an error ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise CoachError("Could not reach the Anthropic API. Try again in a moment.") from e

        if resp.stop_reason == "refusal":
            raise CoachError("The coach declined to answer that message. Try rephrasing it.")

        blocks = _dump_blocks(resp.content)
        history.append({"role": "assistant", "content": blocks})
        pending.append({"role": "assistant", "kind": "chat", "text": _text_of(blocks), "content": blocks})

        tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
        if resp.stop_reason != "tool_use" or not tool_uses:
            break

        results = []
        for tu in tool_uses:
            out, is_error = _apply_tool(tu, effects)
            if tu["name"] == "set_stage" and not is_error:
                stage = effects["stage"]
            if tu["name"] == "show_quiz" and not is_error:
                pending[-1]["quiz"] = tu["input"]
            results.append({"type": "tool_result", "tool_use_id": tu["id"], "content": out,
                            **({"is_error": True} if is_error else {})})
        history.append({"role": "user", "content": results})
        pending.append({"role": "user", "kind": "tool_result", "text": "", "content": results})

    # ---- the turn worked: save it
    saved_ids = []
    for m in pending:
        msg_id = conn.insert(
            "INSERT INTO messages(user_id, slug, role, kind, text, api_content, stage, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, slug, m["role"], m["kind"], m["text"], json.dumps(m["content"]), stage, db.now()),
        )
        saved_ids.append(msg_id)
        if m.get("quiz"):
            conn.execute("INSERT INTO quizzes(user_id, slug, message_id, payload, created_at) VALUES (?, ?, ?, ?, ?)",
                         (user_id, slug, msg_id, json.dumps(m["quiz"]), db.now()))
    for s in effects["slips"]:
        db.add_slip(conn, user_id, slug, s["kind"], s.get("detail"), "coach")
    updates: dict = {"last_file_hash": new_hash}
    if effects["stage"]:
        updates["stage"] = effects["stage"]
    if effects["pattern"]:
        updates["pattern"] = effects["pattern"]
    db.update_progress(conn, user_id, slug, **updates)
    return {"message_ids": saved_ids, "effects": effects}


def _apply_tool(tu: dict, effects: dict) -> tuple[str, bool]:
    name, args = tu["name"], tu.get("input") or {}
    if name == "set_stage":
        try:
            stage = int(args.get("stage"))
        except (TypeError, ValueError):
            return "stage must be a number from 1 to 6.", True
        if not 1 <= stage <= 6:
            return "stage must be from 1 to 6.", True
        effects["stage"] = stage
        return f"The learner is now on stage {stage}: {STAGES[stage]}.", False
    if name == "log_slip":
        kind = args.get("kind")
        if kind not in SLIP_KINDS:
            return f"kind must be one of: {', '.join(SLIP_KINDS)}.", True
        effects["slips"].append({"kind": kind, "detail": str(args.get("detail") or "")[:300]})
        return "Logged.", False
    if name == "set_pattern":
        pattern = str(args.get("pattern") or "").strip()
        if not pattern:
            return "pattern is empty.", True
        effects["pattern"] = pattern[:80]
        return f"Pattern recorded: {pattern}.", False
    if name == "show_quiz":
        problem = validate_quiz(args)
        if problem:
            return problem + " Call show_quiz again with a fixed quiz.", True
        effects["quiz"] = args
        return ("The quiz is on screen now. Don't reveal the answers. Wait: the learner's choices will be sent "
                "to you in their next message."), False
    return f"Unknown tool {name}.", True


# ------------------------------------------------------------ helper messages

def check_message(rel_file: str, code: str, result: dict, failed_in_a_row: int) -> str:
    lines = [f'I clicked "Check my file" for {rel_file}.', "", "My code:", f"```python\n{code}\n```", "", "Results:"]
    if result.get("syntax_error"):
        se = result["syntax_error"]
        lines.append(f"- Syntax error on line {se['line']}: {se['msg']}: `{se['text']}`")
    if result.get("setup_error"):
        lines.append(f"- The file crashed before the tests ran:\n{result['setup_error']['error']}")
    for a in result.get("asserts", []):
        line = f"- line {a['line']}: `{a['source']}` -> {a['status']}"
        if a["status"] == "failed" and "actual" in a:
            line += f" (got {a['actual']}, expected {a['expected']})"
        if a["status"] == "error":
            line += f"\n{a.get('error', '')}"
        lines.append(line)
    if result.get("statement_error"):
        st = result["statement_error"]
        lines.append(f"- line {st['line']}: `{st['source']}` crashed, so later lines did not run:\n{st['error']}")
    if result.get("timed_out"):
        lines.append(f"- Timed out after {result['timeout_seconds']}s while running line {result.get('running_line')}"
                     " (probably a loop that never ends).")
    if result.get("all_passed"):
        lines.append("- All asserts passed.")
    lines.append(f"\nFailed checks in a row (including this one): {failed_in_a_row}")
    lines.append("Please review this following the checking rules, carrying on from what we were just discussing.")
    return "\n".join(lines)


def quiz_answers_message(quiz: dict, answers: dict) -> str:
    lines = ["My quiz answers:"]
    for i, q in enumerate(quiz.get("questions", [])):
        picked = answers.get(str(i))
        if picked is None:
            lines.append(f"{i + 1}. {q['question']}: skipped")
            continue
        opt = q["options"][int(picked)]
        verdict = "correct" if int(picked) == int(q["correct_index"]) else "wrong"
        lines.append(f"{i + 1}. {q['question']}: I picked \"{opt['text']}\" ({verdict})")
    return "\n".join(lines)
