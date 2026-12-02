"""Static configuration from environment variables.

Settings you can change from the dashboard (poll interval, model, ...) live in the
database instead; see db.get_settings().
"""

import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PRR_DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "pr-reviewer.db"
REPOS_DIR = DATA_DIR / "repos"
WORKTREES_DIR = DATA_DIR / "worktrees"
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

HOST = os.environ.get("PRR_HOST", "127.0.0.1")
PORT = int(os.environ.get("PRR_PORT", "8484"))
# Host names the dashboard may be reached by. Requests for any other Host are refused,
# which stops DNS-rebinding attacks from a web page you visit. Comma-separated.
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("PRR_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if h.strip()
]

GH_BIN = os.environ.get("PRR_GH_BIN") or shutil.which("gh") or "gh"
GIT_BIN = os.environ.get("PRR_GIT_BIN") or shutil.which("git") or "git"
CLAUDE_BIN = os.environ.get("PRR_CLAUDE_BIN") or shutil.which("claude") or "claude"

REVIEW_TIMEOUT_SECONDS = int(os.environ.get("PRR_REVIEW_TIMEOUT", "1200"))
# Diffs longer than this are cut off in the prompt; Claude reads the rest from the checkout.
MAX_DIFF_CHARS = 150_000
