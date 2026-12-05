"""Turns the events from a "Check my file" run into a result summary.

The learner's code never runs on the server. The browser runs app/_harness.py
in Pyodide (a Web Worker with a timeout) and posts the harness's events here.
The summary only ever affects that learner's own progress.
"""

from ._harness import MARK

MAX_EVENTS = 500
MAX_TEXT = 4000
EVENT_TYPES = {"start", "assert", "syntax_error", "setup_error", "statement_error", "no_main", "stdout", "done"}


def _clean_value(v):
    if isinstance(v, str):
        return v[:MAX_TEXT]
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v
    return str(v)[:MAX_TEXT]


def clean_events(raw) -> list[dict]:
    """Keep only well-formed harness events, with bounded sizes."""
    if not isinstance(raw, list):
        return []
    out = []
    for e in raw[:MAX_EVENTS]:
        if not isinstance(e, dict) or e.get("type") not in EVENT_TYPES:
            continue
        out.append({str(k)[:40]: _clean_value(v) for k, v in list(e.items())[:12]})
    return out


def parse_stdout(stdout: str) -> list[dict]:
    """Events from the harness's printed output (used when it runs as a script)."""
    import json

    events = []
    for line in stdout.splitlines():
        if line.startswith(MARK):
            try:
                events.append(json.loads(line[len(MARK):]))
            except ValueError:
                pass
    return events


def summarize(events: list[dict], stderr: str, timed_out: bool, timeout: float) -> dict:
    events = clean_events(events)
    asserts = [e for e in events if e["type"] == "assert" and e.get("status") in ("passed", "failed", "error")]
    result = {
        "asserts": asserts,
        "passed": sum(a["status"] == "passed" for a in asserts),
        "failed": sum(a["status"] == "failed" for a in asserts),
        "errored": sum(a["status"] == "error" for a in asserts),
        "syntax_error": next((e for e in events if e["type"] == "syntax_error"), None),
        "setup_error": next((e for e in events if e["type"] == "setup_error"), None),
        "statement_error": next((e for e in events if e["type"] == "statement_error"), None),
        "no_main": any(e["type"] == "no_main" for e in events),
        "stdout": next((e.get("text") or "" for e in events if e["type"] == "stdout"), ""),
        "stderr": (stderr or "")[-2000:],
        "timed_out": bool(timed_out),
        "timeout_seconds": timeout,
        "running_line": None,
    }
    if timed_out:
        starts = [e for e in events if e["type"] == "start"]
        result["running_line"] = starts[-1].get("line") if starts else None
    problems = (result["failed"] or result["errored"] or result["syntax_error"] or result["setup_error"]
                or result["statement_error"] or result["timed_out"])
    result["all_passed"] = bool(asserts) and not problems
    return result
