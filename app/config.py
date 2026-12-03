"""Static configuration from environment variables.

Settings you can change from the dashboard (poll interval, model, ...) live in the
database instead; see db.get_settings().
"""

import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PRR_DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "pr-reviewer.db"
REPOS_DIR = DATA_DIR / "repos"
WORKTREES_DIR = DATA_DIR / "worktrees"
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

HOST = os.environ.get("PRR_HOST", "127.0.0.1")
PORT = int(os.environ.get("PRR_PORT", "8484"))


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


def _flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


# The address people open the dashboard at. Login redirects come back here.
PUBLIC_URL = os.environ.get("PRR_PUBLIC_URL", f"http://{'127.0.0.1' if HOST == '0.0.0.0' else HOST}:{PORT}").rstrip("/")

# Host names the dashboard may be reached by. Requests for any other Host are refused,
# which stops DNS-rebinding attacks from a web page you visit. Comma-separated.
ALLOWED_HOSTS = _list("PRR_ALLOWED_HOSTS", "127.0.0.1,localhost")
_public_host = urlsplit(PUBLIC_URL).hostname
if _public_host and _public_host not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_public_host)

# ---------------------------------------------------------------- login

# Off: no login, whoever opens the dashboard can do everything (the default, for running on
# your own machine). On: people sign in with one of the providers below.
AUTH_ENABLED = os.environ.get("PRR_AUTH", "off").strip().lower() in ("on", "true", "1", "yes")
# Signs sessions and encrypts stored GitHub tokens. Required when login is on.
SECRET_KEY = os.environ.get("PRR_SECRET_KEY", "")
SESSION_DAYS = int(os.environ.get("PRR_SESSION_DAYS", "7"))
# These people become administrators the first time they sign in.
ADMIN_EMAILS = [e.lower() for e in _list("PRR_ADMIN_EMAILS")]
# Anyone with a verified address in these domains may sign in (with no access until given
# a role). Others need an administrator to add them first.
ALLOWED_EMAIL_DOMAINS = [d.lower().lstrip("@") for d in _list("PRR_ALLOWED_EMAIL_DOMAINS")]
# Lets the dashboard listen on a network address with login off, for when another
# proxy in front of it handles authentication.
ALLOW_UNAUTHENTICATED_NETWORK = _flag("PRR_ALLOW_UNAUTHENTICATED_NETWORK")

AUTH0_DOMAIN = os.environ.get("PRR_AUTH0_DOMAIN", "").removeprefix("https://").rstrip("/")
AUTH0_CLIENT_ID = os.environ.get("PRR_AUTH0_CLIENT_ID", "")
AUTH0_CLIENT_SECRET = os.environ.get("PRR_AUTH0_CLIENT_SECRET", "")

GOOGLE_CLIENT_ID = os.environ.get("PRR_GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("PRR_GOOGLE_CLIENT_SECRET", "")

# Any other OpenID Connect provider (Okta, Keycloak, Microsoft Entra, ...).
OIDC_ISSUER = os.environ.get("PRR_OIDC_ISSUER", "").rstrip("/")
OIDC_CLIENT_ID = os.environ.get("PRR_OIDC_CLIENT_ID", "")
OIDC_CLIENT_SECRET = os.environ.get("PRR_OIDC_CLIENT_SECRET", "")
OIDC_NAME = os.environ.get("PRR_OIDC_NAME", "Single sign-on")

# A GitHub App (recommended) or OAuth App. Used both to sign in and to let people post
# comments and approvals as themselves.
GITHUB_CLIENT_ID = os.environ.get("PRR_GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET = os.environ.get("PRR_GITHUB_CLIENT_SECRET", "")
# OAuth App scopes. Signing in only needs the first set; posting needs "repo" (private
# repositories) or "public_repo". GitHub Apps ignore scopes and use the app's permissions.
GITHUB_LOGIN_SCOPES = os.environ.get("PRR_GITHUB_LOGIN_SCOPES", "read:user user:email")
GITHUB_POST_SCOPES = os.environ.get("PRR_GITHUB_POST_SCOPES", "read:user user:email repo")

# ---------------------------------------------------------------- Review providers

GITLAB_TOKEN = os.environ.get("PRR_GITLAB_TOKEN", "")
BITBUCKET_TOKEN = os.environ.get("PRR_BITBUCKET_TOKEN", "")
SCM_PROJECT_MAP = os.environ.get("PRR_SCM_PROJECT_MAP", "")

JIRA_SITE = os.environ.get("PRR_JIRA_SITE", "").strip().lower()
JIRA_EMAIL = os.environ.get("PRR_JIRA_EMAIL", "")
JIRA_API_TOKEN = os.environ.get("PRR_JIRA_API_TOKEN", "")
JIRA_PROJECT_MAP = os.environ.get("PRR_JIRA_PROJECT_MAP", "")
JIRA_CRITERIA_FIELD = os.environ.get("PRR_JIRA_CRITERIA_FIELD", "").strip()
JIRA_AI = _flag("PRR_JIRA_AI")

FIX_PROPOSALS_ENABLED = _flag("PRR_FIX_PROPOSALS")
PR_CHAT_ENABLED = _flag("PRR_PR_CHAT")
REVIEW_VERIFY_PROVIDER = os.environ.get("PRR_REVIEW_VERIFY_PROVIDER", "").strip().lower()
REVIEW_VERIFY_MODEL = os.environ.get("PRR_REVIEW_VERIFY_MODEL", "").strip()
REVIEW_PROVIDER = os.environ.get("PRR_REVIEW_PROVIDER", "claude").strip().lower()
OPENAI_API_KEY = os.environ.get("PRR_OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
GEMINI_API_KEY = os.environ.get("PRR_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY", "")
OLLAMA_PORT = os.environ.get("PRR_OLLAMA_PORT", "11434")
PROVIDER_MODEL = os.environ.get("PRR_PROVIDER_MODEL", "").strip()

# ---------------------------------------------------------------- Claude

# login: Claude Code's own login (subscription). api_key: ANTHROPIC_API_KEY.
# auto: the login first, and the API key if that fails (for example at a usage limit).
CLAUDE_AUTH = os.environ.get("PRR_CLAUDE_AUTH", "login").strip().lower()
ANTHROPIC_API_KEY = os.environ.get("PRR_ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")

GH_BIN = os.environ.get("PRR_GH_BIN") or shutil.which("gh") or "gh"
GIT_BIN = os.environ.get("PRR_GIT_BIN") or shutil.which("git") or "git"
CLAUDE_BIN = os.environ.get("PRR_CLAUDE_BIN") or shutil.which("claude") or "claude"

MCP_PROJECT_SCOPE = os.environ.get("PRR_MCP_PROJECT_SCOPE", "").strip().lower()
MCP_TOKEN_SHA256 = os.environ.get("PRR_MCP_TOKEN_SHA256", "").strip().lower()
AI_DAILY_CALL_LIMIT = int(os.environ.get("PRR_AI_DAILY_CALL_LIMIT", "0"))
REVIEW_WORKERS = int(os.environ.get("PRR_REVIEW_WORKERS", "1"))
REVIEW_TIMEOUT_SECONDS = int(os.environ.get("PRR_REVIEW_TIMEOUT", "1200"))
# Diffs longer than this are cut off in the prompt; Claude reads the rest from the checkout.
MAX_DIFF_CHARS = 150_000


def problems() -> list[str]:
    """Configuration mistakes that should stop the server from starting."""
    from . import jira
    from .review_providers import PROVIDERS

    errors = jira.configuration_problems()
    if (MCP_PROJECT_SCOPE or MCP_TOKEN_SHA256) and not (
        re.fullmatch(r"[a-f0-9]{32}", MCP_PROJECT_SCOPE) and re.fullmatch(r"[a-f0-9]{64}", MCP_TOKEN_SHA256)
    ):
        errors.append("MCP requires a valid PRR_MCP_PROJECT_SCOPE and PRR_MCP_TOKEN_SHA256")
    if AI_DAILY_CALL_LIMIT < 0:
        errors.append("PRR_AI_DAILY_CALL_LIMIT must be non-negative")
    if not 1 <= REVIEW_WORKERS <= 8:
        errors.append("PRR_REVIEW_WORKERS must be between 1 and 8")
    if REVIEW_VERIFY_PROVIDER and REVIEW_VERIFY_PROVIDER not in PROVIDERS:
        errors.append(f"PRR_REVIEW_VERIFY_PROVIDER must be one of: {', '.join(sorted(PROVIDERS))}")
    if REVIEW_PROVIDER not in PROVIDERS:
        errors.append(f"PRR_REVIEW_PROVIDER must be one of: {', '.join(sorted(PROVIDERS))}")
    if "claude" in (REVIEW_PROVIDER, REVIEW_VERIFY_PROVIDER) and CLAUDE_AUTH not in ("login", "api_key", "auto"):
        errors.append("PRR_CLAUDE_AUTH must be login, api_key or auto")
    if "claude" in (REVIEW_PROVIDER, REVIEW_VERIFY_PROVIDER) and CLAUDE_AUTH in ("api_key", "auto") and not ANTHROPIC_API_KEY:
        errors.append(f"PRR_CLAUDE_AUTH={CLAUDE_AUTH} needs ANTHROPIC_API_KEY (or PRR_ANTHROPIC_API_KEY)")
    if "codex" in (REVIEW_PROVIDER, REVIEW_VERIFY_PROVIDER) and not OPENAI_API_KEY:
        errors.append("PRR_REVIEW_PROVIDER=codex needs PRR_OPENAI_API_KEY (or OPENAI_API_KEY)")
    if "gemini" in (REVIEW_PROVIDER, REVIEW_VERIFY_PROVIDER) and not GEMINI_API_KEY:
        errors.append("PRR_REVIEW_PROVIDER=gemini needs PRR_GEMINI_API_KEY (or GEMINI_API_KEY)")
    if "ollama" in (REVIEW_PROVIDER, REVIEW_VERIFY_PROVIDER) and not (
        OLLAMA_PORT.isascii() and OLLAMA_PORT.isdecimal() and len(OLLAMA_PORT) <= 5
        and 1 <= int(OLLAMA_PORT) <= 65535
    ):
        errors.append("PRR_OLLAMA_PORT must be a valid TCP port")
    loopback = HOST in ("127.0.0.1", "localhost", "::1")
    if not AUTH_ENABLED and not loopback and not ALLOW_UNAUTHENTICATED_NETWORK:
        errors.append(
            f"Login is off but PRR_HOST={HOST} accepts connections from the network. Turn login on "
            "(PRR_AUTH=on), listen on 127.0.0.1, or set PRR_ALLOW_UNAUTHENTICATED_NETWORK=1 if a proxy "
            "in front handles authentication."
        )
    if AUTH_ENABLED:
        if len(SECRET_KEY) < 32:
            errors.append("PRR_AUTH=on needs PRR_SECRET_KEY of at least 32 characters (e.g. `openssl rand -hex 32`)")
        if not any([AUTH0_DOMAIN, GOOGLE_CLIENT_ID, GITHUB_CLIENT_ID, OIDC_ISSUER]):
            errors.append("PRR_AUTH=on needs at least one login provider (Auth0, Google, GitHub or OIDC)")
        if not ADMIN_EMAILS:
            errors.append("PRR_AUTH=on needs PRR_ADMIN_EMAILS so someone can manage users")
    return errors
