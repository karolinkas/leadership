"""Settings, read from .env and the environment."""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "src" / "knowledge"
WEB = ROOT / "src" / "web"

load_dotenv(ROOT / ".env")

LOGS = Path(os.getenv("DATA_DIR") or ROOT / "logs")
# HOSTED turns on the public beta: limits, other origins, and no message text in logs.
HOSTED = os.getenv("HOSTED") == "true"
SITE_ORIGIN = os.getenv("SITE_ORIGIN") or ""
API_HOST = os.getenv("API_HOST") or ""
REQUEST_ACCESS_URL = "https://inaedera.com/pages/contact"
MAX_MESSAGES = int(os.getenv("MAX_MESSAGES") or 15)       # per beta conversation
MAX_PER_IP = int(os.getenv("MAX_PER_IP") or 3)
KEEP_DAYS = 90
DAILY_BUDGET_USD = float(os.getenv("DAILY_BUDGET_USD") or 5)
MAX_BODY_BYTES = 4_000_000

MODEL = os.getenv("MODEL") or "claude-opus-5-5"
EFFORT = os.getenv("EFFORT") or "medium"
PORT = int(os.getenv("PORT") or 4321)
# Where the local server listens. In Docker it must be 0.0.0.0; the host check still allows only localhost.
BIND_HOST = os.getenv("BIND_HOST") or "127.0.0.1"
LOG_USER_INPUT = not HOSTED and (os.getenv("LOG_USER_INPUT") or "true").lower() != "false"

MAX_TOKENS = 16_000
MAX_STEPS = 12          # API calls per run, so a confused agent cannot loop forever
MAX_SEARCHES = 4
MIN_QUESTIONS, MAX_QUESTIONS = 3, 5
MAX_LINK_RETRIES = 2
MAX_INPUT_CHARS = 8_000

# Miro add-on, local only: approved brainstorm ideas go to this board in the owner's Miro account.
MIRO_TOKEN = os.getenv("MIRO_TOKEN") or ""
MIRO_BOARD_ID = os.getenv("MIRO_BOARD_ID") or ""


def miro_ready() -> bool:
    """Never when hosted: visitors' ideas would end up in the owner's Miro account."""
    return not HOSTED and bool(MIRO_TOKEN and MIRO_BOARD_ID)


def has_api_key() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


_local_secret = secrets.token_bytes(32)


def secret() -> bytes:
    """Signs browser memory and access links. Without STATE_SECRET, memory ends with the server."""
    value = os.getenv("STATE_SECRET")
    if value:
        return value.encode()
    if HOSTED:
        raise RuntimeError("STATE_SECRET is required when HOSTED=true")
    return _local_secret


def system_prompt() -> str:
    """Byte-identical on every request, which caching and replayed thinking need."""
    names = ("system_prompt.md", "sinek_prompt.md", "brown_prompt.md")
    return "\n\n".join((KNOWLEDGE / n).read_text("utf-8").strip() for n in names)
