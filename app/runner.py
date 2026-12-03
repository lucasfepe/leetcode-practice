"""Runs a practice file in a subprocess with a timeout. Only files in problems/."""

import json
import subprocess
import sys
from pathlib import Path

from . import config
from ._harness import MARK

HARNESS = Path(__file__).with_name("_harness.py")


class NotAProblemFile(ValueError):
    pass


def resolve_problem_file(name: str, problems_dir: Path | None = None) -> Path:
    """Accept 'problems/x.py', 'x.py' or an absolute path, but only inside problems/."""
    base = (problems_dir or config.PROBLEMS_DIR).resolve()
    candidate = Path(name)
    if not candidate.is_absolute():
        from_root = (config.ROOT / candidate).resolve()
        candidate = from_root if base in from_root.parents else base / candidate
    path = candidate.resolve()
    if base not in path.parents or path.suffix != ".py":
        raise NotAProblemFile("Only .py files inside problems/ can be run.")
    if not path.is_file():
        raise NotAProblemFile(f"{path.name} does not exist.")
    return path


def run_file(path: Path, timeout: float | None = None) -> dict:
    timeout = timeout or config.RUN_TIMEOUT
    cmd = [sys.executable, "-I", "-X", "utf8", str(HARNESS), str(path)]
    timed_out = False
    try:
        proc = subprocess.run(cmd, cwd=path.parent, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
        stdout, stderr = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        timed_out = True
        stdout = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = e.stderr.decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
    return summarize(stdout, stderr, timed_out, timeout)


def summarize(stdout: str, stderr: str, timed_out: bool, timeout: float) -> dict:
    events = []
    for line in stdout.splitlines():
        if line.startswith(MARK):
            try:
                events.append(json.loads(line[len(MARK):]))
            except ValueError:
                pass
    asserts = [e for e in events if e.get("type") == "assert"]
    result = {
        "asserts": asserts,
        "passed": sum(a["status"] == "passed" for a in asserts),
        "failed": sum(a["status"] == "failed" for a in asserts),
        "errored": sum(a["status"] == "error" for a in asserts),
        "syntax_error": next((e for e in events if e["type"] == "syntax_error"), None),
        "setup_error": next((e for e in events if e["type"] == "setup_error"), None),
        "statement_error": next((e for e in events if e["type"] == "statement_error"), None),
        "no_main": any(e["type"] == "no_main" for e in events),
        "stdout": next((e["text"] for e in events if e["type"] == "stdout"), ""),
        "stderr": stderr[-2000:],
        "timed_out": timed_out,
        "timeout_seconds": timeout,
        "running_line": None,
    }
    if timed_out:
        starts = [e for e in events if e.get("type") == "start"]
        result["running_line"] = starts[-1]["line"] if starts else None
    problems = (result["failed"] or result["errored"] or result["syntax_error"] or result["setup_error"]
                or result["statement_error"] or timed_out)
    result["all_passed"] = bool(asserts) and not problems
    return result
