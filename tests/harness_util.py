"""Runs app/_harness.py the way the browser does, but in a local subprocess (tests only)."""

import subprocess
import sys
from pathlib import Path

from app import runner

HARNESS = Path(__file__).resolve().parent.parent / "app" / "_harness.py"


def run_with_harness(src: str, tmp_path: Path, timeout: float = 20) -> dict:
    path = tmp_path / "solution.py"
    path.write_text(src, encoding="utf-8")
    timed_out = False
    try:
        proc = subprocess.run([sys.executable, "-I", "-X", "utf8", str(HARNESS), str(path)], cwd=tmp_path,
                              capture_output=True, text=True, encoding="utf-8", timeout=timeout)
        stdout, stderr = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        timed_out = True
        stdout = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = ""
    return runner.summarize(runner.parse_stdout(stdout), stderr, timed_out, timeout)
