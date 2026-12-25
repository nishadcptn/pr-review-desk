"""Signing in with Auth0, Google, GitHub or any OpenID Connect provider, and sessions.

Only used when PRR_AUTH=on. Sign-in uses the authorization code flow with PKCE. ID tokens
come straight from the provider's token endpoint over TLS, so their claims are checked
(issuer, audience, expiry, nonce) without verifying the signature, as OpenID Connect
Core 1.0 section 3.1.3.7 allows.

Connecting GitHub stores the person's GitHub token, encrypted with PRR_SECRET_KEY, so
comments and approvals can be posted as them.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request as UrlRequest, urlopen

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import config, db
from .service import now

log = logging.getLogger("pr_reviewer.auth")

SESSION_COOKIE = "prr_session"
LOGIN_STATE_MINUTES = 10
OAUTH_COOKIE = "prr_oauth"


class AuthError(Exception):
    pass


# ---------------------------------------------------------------- providers

@dataclass
class Provider:
    id: str
    name: str
    kind: str  # oidc | github
    client_id: str
    client_secret: str
    issuer: str = ""


def providers() -> list[Provider]:
    found = []
    if config.AUTH0_DOMAIN and config.AUTH0_CLIENT_ID:
        found.append(Provider("auth0", "Auth0", "oidc", config.AUTH0_CLIENT_ID, config.AUTH0_CLIENT_SECRET,
                              f"https://{config.AUTH0_DOMAIN}/"))
    if config.GOOGLE_CLIENT_ID:
        found.append(Provider("google", "Google", "oidc", config.GOOGLE_CLIENT_ID, config.GOOGLE_CLIENT_SECRET,
                              "https://accounts.google.com"))
    if config.GITHUB_CLIENT_ID:
        found.append(Provider("github", "GitHub", "github", config.GITHUB_CLIENT_ID, config.GITHUB_CLIENT_SECRET))
    if config.OIDC_ISSUER and config.OIDC_CLIENT_ID:
        found.append(Provider("oidc", config.OIDC_NAME, "oidc", config.OIDC_CLIENT_ID, config.OIDC_CLIENT_SECRET,
                              config.OIDC_ISSUER))
    return found


def _provider(provider_id: str) -> Provider:
    for p in providers():
        if p.id == provider_id:
            return p
    raise HTTPException(404, "Unknown login provider")


def _redirect_uri(provider_id: str) -> str:
    return f"{config.PUBLIC_URL}/api/auth/callback/{provider_id}"


def _http(url: str, data: dict | None = None, token: str | None = None) -> dict | list:
    headers = {"Accept": "application/json", "User-Agent": "pr-reviewer"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = urlencode(data).encode() if data is not None else None
    try:
        with urlopen(UrlRequest(url, data=body, headers=headers), timeout=15) as res:
            return json.loads(res.read() or b"{}")
    except HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise AuthError(f"{url.split('?')[0]} returned {e.code}: {detail}")
    except URLError as e:
        raise AuthError(f"Couldn't reach {url.split('?')[0]}: {e.reason}")


_discovery: dict[str, tuple[float, dict]] = {}


def _discover(issuer: str) -> dict:
    cached = _discovery.get(issuer)
    if cached and cached[0] > time.time():
        return cached[1]
    doc = _http(f"{issuer.rstrip('/')}/.well-known/openid-configuration")
    _discovery[issuer] = (time.time() + 3600, doc)
    return doc


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _claims(id_token: str) -> dict:
    try:
        payload = id_token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as e:
        raise AuthError(f"The provider returned an unreadable ID token: {e}")


# ---------------------------------------------------------------- the flow

def start(provider_id: str, purpose: str, next_path: str, user_id: int | None = None) -> tuple[str, str]:
    """Remember a sign-in in progress and return its provider URL and state."""
    p = _provider(provider_id)
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    db.execute(
        "INSERT INTO login_states (state, provider, purpose, nonce, verifier, user_id, next_path, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (state, p.id, purpose, nonce, verifier, user_id, next_path, now()),
    )
    params = {
        "client_id": p.client_id,
        "redirect_uri": _redirect_uri(p.id),
        "state": state,
        "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256",
    }
    if p.kind == "github":
        params["scope"] = config.GITHUB_POST_SCOPES if purpose == "connect" else config.GITHUB_LOGIN_SCOPES
        return f"https://github.com/login/oauth/authorize?{urlencode(params)}", state
    params |= {"response_type": "code", "scope": "openid email profile", "nonce": nonce}
    return f"{_discover(p.issuer)['authorization_endpoint']}?{urlencode(params)}", state


def _take_state(state: str, provider_id: str) -> dict:
    # Consume atomically so concurrent callbacks cannot both use the same state.
    row = db.row("DELETE FROM login_states WHERE state = ? AND provider = ? RETURNING *", (state, provider_id))
    oldest = (datetime.now(timezone.utc) - timedelta(minutes=LOGIN_STATE_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not row or row["created_at"] < oldest:
        raise AuthError("This sign-in link has expired. Please try again.")
    return row


def _oidc_identity(p: Provider, code: str, st: dict) -> dict:
    meta = _discover(p.issuer)
    tokens = _http(meta["token_endpoint"], {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": _redirect_uri(p.id),
        "client_id": p.client_id,
        "client_secret": p.client_secret,
        "code_verifier": st["verifier"],
    })
    claims = _claims(tokens.get("id_token") or "")
    audience = claims.get("aud")
    audience = audience if isinstance(audience, list) else [audience]
    if claims.get("iss") != meta["issuer"]:
        raise AuthError("The ID token was issued by someone else")
    if p.client_id not in audience:
        raise AuthError("The ID token is for a different application")
    if claims.get("exp", 0) < time.time():
        raise AuthError("The ID token has expired")
    if claims.get("nonce") != st["nonce"]:
        raise AuthError("The ID token doesn't match this sign-in")
    if not claims.get("email") or claims.get("email_verified") is False:
        raise AuthError("Your account needs a verified email address to sign in")
    return {
        "subject": str(claims["sub"]),
        "email": claims["email"],
        "name": claims.get("name") or claims.get("nickname") or "",
        "avatar_url": claims.get("picture"),
    }


def _github_identity(p: Provider, code: str, st: dict) -> dict:
    tokens = _http("https://github.com/login/oauth/access_token", {
        "client_id": p.client_id,
        "client_secret": p.client_secret,
        "code": code,
        "redirect_uri": _redirect_uri(p.id),
        "code_verifier": st["verifier"],
    })
    if "access_token" not in tokens:
        raise AuthError(f"GitHub didn't issue a token: {tokens.get('error_description') or tokens.get('error')}")
    token = tokens["access_token"]
    user = _http("https://api.github.com/user", token=token)
    email = None
    try:
        emails = _http("https://api.github.com/user/emails", token=token)
        email = next((e["email"] for e in emails if e.get("primary") and e.get("verified")), None)
    except AuthError:
        email = user.get("email")  # a public email on GitHub is always a verified one
    if not email:
        raise AuthError("Your GitHub account needs a verified email address (and the app needs email access)")
    return {
        "subject": str(user["id"]),
        "email": email,
        "name": user.get("name") or user["login"],
        "avatar_url": user.get("avatar_url"),
        "github": {
            "login": user["login"],
            "token": token,
            "refresh_token": tokens.get("refresh_token"),
            "expires_in": tokens.get("expires_in"),
            "scopes": tokens.get("scope", ""),
        },
    }


def _oauth_cookie_name() -> str:
    # __Host- prevents sibling subdomains from setting this cookie on HTTPS deployments.
    return f"__Host-{OAUTH_COOKIE}" if config.PUBLIC_URL.startswith("https://") else OAUTH_COOKIE


def _oauth_binding(state: str) -> str:
    # The state is visible in the provider URL. Authenticate it using a dedicated
    # HMAC context so knowing the URL is not enough to supply the cookie.
    return hmac.new(config.SECRET_KEY.encode(), b"prr-oauth-browser:" + state.encode(), hashlib.sha256).hexdigest()


def _binding_matches(state: str, binding: str | None) -> bool:
    return bool(state and binding) and hmac.compare_digest(_oauth_binding(state).encode(), binding.encode())


def _start_redirect(provider_id: str, purpose: str, next_path: str, user_id: int | None = None) -> RedirectResponse:
    url, state = start(provider_id, purpose, next_path, user_id)
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(
        _oauth_cookie_name(), _oauth_binding(state),
        max_age=LOGIN_STATE_MINUTES * 60,
        httponly=True, samesite="lax",
        secure=config.PUBLIC_URL.startswith("https://"), path="/",
    )
    return response


def _clear_oauth_cookie(response) -> None:
    response.delete_cookie(
        _oauth_cookie_name(), path="/", httponly=True, samesite="lax",
        secure=config.PUBLIC_URL.startswith("https://"),
    )


def finish(provider_id: str, code: str, state: str, *, browser_binding: str | None,
           current_user_id: int | None) -> tuple[dict, int]:
    """Complete a browser-bound sign-in. Returns the login state and the user's id."""
    if not _binding_matches(state, browser_binding):
        raise AuthError("This sign-in link has expired or belongs to another browser. Please try again.")
    st = _take_state(state, provider_id)
    if st["purpose"] == "connect":
        if (current_user_id is None or current_user_id != st["user_id"]
                or not db.row("SELECT id FROM users WHERE id = ? AND disabled = 0", (current_user_id,))):
            raise AuthError("Sign in to the same account before connecting GitHub. Please try again.")
    p = _provider(provider_id)
    ident = _github_identity(p, code, st) if p.kind == "github" else _oidc_identity(p, code, st)

    if st["purpose"] == "connect":
        user_id = st["user_id"]
        other = db.row("SELECT user_id FROM identities WHERE provider = ? AND subject = ?", (p.id, ident["subject"]))
        if other and other["user_id"] != user_id:
            raise AuthError("That GitHub account is already connected to another user")
    else:
        user_id = _user_for_login(p.id, ident)

    db.execute(
        "INSERT OR IGNORE INTO identities (provider, subject, user_id) VALUES (?, ?, ?)",
        (p.id, ident["subject"], user_id),
    )
    if "github" in ident:
        _store_github(user_id, ident["github"])
    return st, user_id


def _user_for_login(provider_id: str, ident: dict) -> int:
    email = ident["email"].strip().lower()
    linked = db.row(
        "SELECT u.* FROM identities i JOIN users u ON u.id = i.user_id WHERE i.provider = ? AND i.subject = ?",
        (provider_id, ident["subject"]),
    )
    user = linked or db.row("SELECT * FROM users WHERE email = ?", (email,))
    is_admin = email in config.ADMIN_EMAILS
    if user is None:
        domain = email.rsplit("@", 1)[-1]
        if not (is_admin or domain in config.ALLOWED_EMAIL_DOMAINS):
            raise AuthError(f"{email} doesn't have access. Ask an administrator to add you.")
        user_id = db.execute(
            "INSERT INTO users (email, name, avatar_url, is_admin, created_at) VALUES (?, ?, ?, ?, ?)",
            (email, ident["name"], ident["avatar_url"], int(is_admin), now()),
        )
        user = db.row("SELECT * FROM users WHERE id = ?", (user_id,))
    if user["disabled"]:
        raise AuthError("Your account has been disabled. Ask an administrator.")
    db.execute(
        "UPDATE users SET name = COALESCE(NULLIF(?, ''), name), avatar_url = COALESCE(?, avatar_url), "
        "is_admin = MAX(is_admin, ?), last_login_at = ? WHERE id = ?",
        (ident["name"], ident["avatar_url"], int(is_admin), now(), user["id"]),
    )
    return user["id"]


# ---------------------------------------------------------------- GitHub tokens

def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(config.SECRET_KEY.encode()).digest()))


def _encrypt(value: str | None) -> str | None:
    return _fernet().encrypt(value.encode()).decode() if value else None


def _decrypt(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        log.warning("A stored GitHub token can't be decrypted; was PRR_SECRET_KEY changed?")
        return None


def _store_github(user_id: int, gh: dict) -> None:
    expires = None
    if gh.get("expires_in"):
        expires = (datetime.now(timezone.utc) + timedelta(seconds=int(gh["expires_in"]))).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.execute(
        "UPDATE users SET github_login = ?, github_token = ?, github_refresh_token = ?, "
        "github_token_expires_at = ?, github_scopes = ? WHERE id = ?",
        (gh["login"], _encrypt(gh["token"]), _encrypt(gh.get("refresh_token")), expires, gh.get("scopes", ""), user_id),
    )


def github_token_usable(user: dict) -> bool:
    """Whether this person's GitHub token can post comments and approvals."""
    if not config.AUTH_ENABLED or not user.get("github_token"):
        return False
    scopes = {s.strip() for s in (user.get("github_scopes") or "").split(",")}
    if scopes & {"repo", "public_repo"}:
        return True
    # GitHub App user tokens (ghu_...) carry the app's permissions instead of scopes.
    return bool(user.get("github_refresh_token")) or (_decrypt(user["github_token"]) or "").startswith("ghu_")


def github_token(user_id: int) -> str | None:
    """A working GitHub token for the user, refreshed first if it has expired."""
    u = db.row("SELECT * FROM users WHERE id = ?", (user_id,))
    if not u or not github_token_usable(u):
        return None
    if u["github_token_expires_at"] and u["github_token_expires_at"] <= now():
        refresh = _decrypt(u["github_refresh_token"])
        if not refresh:
            return None
        try:
            tokens = _http("https://github.com/login/oauth/access_token", {
                "client_id": config.GITHUB_CLIENT_ID,
                "client_secret": config.GITHUB_CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            })
        except AuthError as e:
            log.warning("Refreshing the GitHub token of user %s failed: %s", user_id, e)
            return None
        if "access_token" not in tokens:
            return None
        _store_github(user_id, {
            "login": u["github_login"],
            "token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token") or refresh,
            "expires_in": tokens.get("expires_in"),
            "scopes": tokens.get("scope", u["github_scopes"] or ""),
        })
        return tokens["access_token"]
    return _decrypt(u["github_token"])


def disconnect_github(user_id: int) -> None:
    db.execute(
        "UPDATE users SET github_login = NULL, github_token = NULL, github_refresh_token = NULL, "
        "github_token_expires_at = NULL, github_scopes = NULL WHERE id = ?",
        (user_id,),
    )
    db.execute("DELETE FROM identities WHERE provider = 'github' AND user_id = ?", (user_id,))


# ---------------------------------------------------------------- sessions

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(days=config.SESSION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (_hash(token), user_id, now(), expires),
    )
    return token


def session_user_id(request: Request) -> int | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = db.row("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?", (_hash(token), now()))
    return row["user_id"] if row else None


def end_sessions(user_id: int) -> None:
    db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def _set_cookie(response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE, token,
        max_age=config.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=config.PUBLIC_URL.startswith("https://"),
        path="/",
    )


def _safe_next(path: str | None) -> str:
    # Only same-site paths, so the sign-in can't be used to redirect somewhere else.
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


# ---------------------------------------------------------------- routes

router = APIRouter(prefix="/api/auth")


@router.get("/config")
def auth_config():
    return {
        "enabled": config.AUTH_ENABLED,
        "providers": [{"id": p.id, "name": p.name} for p in providers()] if config.AUTH_ENABLED else [],
        "github_connect": config.AUTH_ENABLED and bool(config.GITHUB_CLIENT_ID),
    }


def _require_enabled() -> None:
    if not config.AUTH_ENABLED:
        raise HTTPException(404, "Login is turned off")


@router.get("/login/{provider_id}")
def login(provider_id: str, next: str = "/"):
    _require_enabled()
    try:
        return _start_redirect(provider_id, "login", _safe_next(next))
    except AuthError as e:
        return RedirectResponse(f"/login?{urlencode({'error': str(e)})}", status_code=303)


@router.get("/connect/github")
def connect_github(request: Request, next: str = "/account"):
    _require_enabled()
    user_id = session_user_id(request)
    if not user_id or not db.row("SELECT id FROM users WHERE id = ? AND disabled = 0", (user_id,)):
        return RedirectResponse("/login", status_code=303)
    return _start_redirect("github", "connect", _safe_next(next), user_id)


@router.get("/callback/{provider_id}")
def callback(request: Request, provider_id: str, code: str = "", state: str = "", error: str = "",
             error_description: str = ""):
    _require_enabled()
    binding = request.cookies.get(_oauth_cookie_name())

    # A callback from another flow must not clear the legitimate browser's cookie.
    def finish_response(response: RedirectResponse) -> RedirectResponse:
        if _binding_matches(state, binding):
            _clear_oauth_cookie(response)
        return response

    if error:
        if _binding_matches(state, binding):
            # Provider cancellation also ends the matching transaction.
            db.execute("DELETE FROM login_states WHERE state = ? AND provider = ?", (state, provider_id))
        return finish_response(RedirectResponse(
            f"/login?{urlencode({'error': error_description or error})}", status_code=303,
        ))
    try:
        st, user_id = finish(provider_id, code, state, browser_binding=binding,
                             current_user_id=session_user_id(request))
    except AuthError as e:
        log.info("Sign-in with %s failed: %s", provider_id, e)
        return finish_response(RedirectResponse(f"/login?{urlencode({'error': str(e)})}", status_code=303))
    from .access import audit, load_user

    user = load_user(user_id)
    if st["purpose"] == "connect":
        audit(user, "github.connect", detail={"login": user.github_login})
        return finish_response(RedirectResponse(_safe_next(st["next_path"]), status_code=303))
    audit(user, "login", detail={"provider": provider_id})
    response = RedirectResponse(_safe_next(st["next_path"]), status_code=303)
    _set_cookie(response, create_session(user_id))
    return finish_response(response)


@router.post("/logout")
def logout(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    _clear_oauth_cookie(response)
    return response
