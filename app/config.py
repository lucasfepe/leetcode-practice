"""Settings, read from the environment (and from .env when it exists).

Two ways to run:
- hosted (Render): DATABASE_URL points at Postgres (Neon);
- local development: no DATABASE_URL, so the app uses SQLite at data/local.db.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


TEMPLATE_PATH = ROOT / "_template.py"
DATA_DIR = ROOT / "data"
FRONTEND_DIST = ROOT / "frontend" / "dist"
HARNESS_PATH = Path(__file__).with_name("_harness.py")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
# COACH_DB exists for testing with throwaway data.
DB_PATH = Path(os.environ.get("COACH_DB", str(DATA_DIR / "local.db")))

COACH_MODEL = os.environ.get("COACH_MODEL", "").strip() or "claude-sonnet-5-5"
# Seconds before "Check my file" stops the code running in the browser.
RUN_TIMEOUT = float(os.environ.get("RUN_TIMEOUT", "10"))
# Coach requests per user per day (UTC). 0 means no limit.
COACH_DAILY_LIMIT = int(os.environ.get("COACH_DAILY_LIMIT", "200"))

HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8765"))

# Render sets RENDER=true. Cookies must be Secure there (HTTPS) but not on http://127.0.0.1.
COOKIE_SECURE = _flag("COOKIE_SECURE", default=os.environ.get("RENDER", "") != "")
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "30"))
INVITE_DAYS = int(os.environ.get("INVITE_DAYS", "7"))


def api_key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip()
