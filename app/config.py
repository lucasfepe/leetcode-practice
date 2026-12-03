"""Paths and settings. Everything lives inside the repo so `git pull` syncs it."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# COACH_PROBLEMS_DIR / COACH_DB / COACH_NO_VSCODE exist for testing with throwaway data.
PROBLEMS_DIR = Path(os.environ.get("COACH_PROBLEMS_DIR", str(ROOT / "problems")))
OPEN_VSCODE = os.environ.get("COACH_NO_VSCODE", "") == ""
TEMPLATE_PATH = ROOT / "_template.py"
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("COACH_DB", str(DATA_DIR / "coach.db")))
FRONTEND_DIST = ROOT / "frontend" / "dist"

COACH_MODEL = os.environ.get("COACH_MODEL", "").strip() or "claude-sonnet-5-5"
RUN_TIMEOUT = float(os.environ.get("RUN_TIMEOUT", "10"))
HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8765"))


def api_key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip()
