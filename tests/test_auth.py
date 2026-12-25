"""Signing in with OpenID Connect and GitHub, against fake providers."""

import base64
import json
import time
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import pytest

from fastapi.testclient import TestClient

from app import auth, config, db
from app.main import app
from tests.conftest import HEADERS, make_user, sign_in

ISSUER = "https://tenant.auth0.example/"


def _id_token(**claims) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"header.{body}.signature"


@pytest.fixture
def auth0(monkeypatch, auth_on):
    monkeypatch.setattr(config, "AUTH0_DOMAIN", "tenant.auth0.example")
    monkeypatch.setattr(config, "AUTH0_CLIENT_ID", "client-1")
    monkeypatch.setattr(config, "AUTH0_CLIENT_SECRET", "secret")
    monkeypatch.setattr(auth, "_discover", lambda issuer: {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}authorize",
        "token_endpoint": f"{ISSUER}oauth/token",
    })
    claims = {"iss": ISSUER, "aud": "client-1", "sub": "auth0|1", "email": "admin@example.com",
              "email_verified": True, "name": "Ada", "exp": time.time() + 300}

    def fake_http(url, data=None, token=None):
        return {"id_token": _id_token(**claims)}

    monkeypatch.setattr(auth, "_http", fake_http)
    return claims


def _sign_in(client, provider="auth0", next_path="/pulls"):
    r = client.get(f"/api/auth/login/{provider}?next={next_path}", follow_redirects=False)
    assert r.status_code == 303
    query = parse_qs(urlsplit(r.headers["location"]).query)
    state = query["state"][0]
    if provider != "github":
        # The provider puts our nonce into the ID token.
        nonce = db.row("SELECT nonce FROM login_states WHERE state = ?", (state,))["nonce"]
        return state, nonce, query
    return state, None, query


def test_oidc_sign_in_creates_admin_and_session(client, auth0):
    state, nonce, query = _sign_in(client)
    assert query["code_challenge_method"] == ["S256"] and query["client_id"] == ["client-1"]
    auth0["nonce"] = nonce
    r = client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/pulls"
    assert auth.SESSION_COOKIE in r.cookies
    me = client.get("/api/me").json()
    assert me["user"]["email"] == "admin@example.com" and me["user"]["is_admin"] is True


def test_oidc_rejects_wrong_nonce(client, auth0):
    state, _, _ = _sign_in(client)
    auth0["nonce"] = "something-else"
    r = client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert r.headers["location"].startswith("/login?error=")
    assert client.get("/api/me").status_code == 401


def test_oidc_rejects_other_audience(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0.update(nonce=nonce, aud="someone-else")
    r = client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert "different+application" in r.headers["location"]


def test_state_can_only_be_used_once(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    client.cookies.clear()
    r = client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert "expired" in r.headers["location"]


def test_unknown_email_is_refused_unless_domain_allowed(client, auth0, monkeypatch):
    state, nonce, _ = _sign_in(client)
    auth0.update(nonce=nonce, email="stranger@other.example", sub="auth0|2")
    r = client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert "doesn%27t+have+access" in r.headers["location"] or "have+access" in r.headers["location"]

    monkeypatch.setattr(config, "ALLOWED_EMAIL_DOMAINS", ["other.example"])
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    me = client.get("/api/me").json()
    # Allowed in, but with no projects until someone gives them a role.
    assert me["user"]["is_admin"] is False and me["projects"] == []


def test_invited_user_is_matched_by_email(client, auth0):
    invited = make_user("rahul@example.com")
    state, nonce, _ = _sign_in(client)
    auth0.update(nonce=nonce, email="Rahul@Example.com", sub="auth0|3")
    client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert client.get("/api/me").json()["user"]["id"] == invited


def test_unverified_email_is_refused(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0.update(nonce=nonce, email_verified=False)
    r = client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert "verified" in r.headers["location"]


def test_next_cannot_redirect_off_site(client, auth0):
    state, nonce, _ = _sign_in(client, next_path="//evil.example/x")
    auth0["nonce"] = nonce
    r = client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert r.headers["location"] == "/"


def test_logout_ends_the_session(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    client.get(f"/api/auth/callback/auth0?code=abc&state={state}", follow_redirects=False)
    assert client.post("/api/auth/logout", headers=HEADERS).status_code == 200
    assert client.get("/api/me").status_code == 401


def test_github_sign_in_stores_token_for_posting_when_scoped(client, auth_on, monkeypatch):
    monkeypatch.setattr(config, "GITHUB_CLIENT_ID", "gh-client")
    monkeypatch.setattr(config, "GITHUB_CLIENT_SECRET", "gh-secret")

    def fake_http(url, data=None, token=None):
        if url.endswith("/access_token"):
            return {"access_token": "ghu_usertoken", "refresh_token": "ghr_r", "expires_in": 28800, "scope": ""}
        if url.endswith("/user"):
            return {"id": 42, "login": "ada-gh", "name": "Ada"}
        return [{"email": "admin@example.com", "primary": True, "verified": True}]

    monkeypatch.setattr(auth, "_http", fake_http)
    state, _, query = _sign_in(client, provider="github")
    assert query["scope"] == [config.GITHUB_LOGIN_SCOPES]
    client.get(f"/api/auth/callback/github?code=abc&state={state}", follow_redirects=False)
    me = client.get("/api/me").json()
    # A GitHub App user token: it can post, as ada-gh.
    assert me["user"]["github_login"] == "ada-gh" and me["user"]["can_post_as_self"] is True
    assert auth.github_token(me["user"]["id"]) == "ghu_usertoken"


def test_login_off_hides_auth_routes(client):
    assert client.get("/api/auth/login/auth0", follow_redirects=False).status_code == 404
    assert client.get("/api/auth/config").json() == {"enabled": False, "providers": [], "github_connect": False}


@pytest.fixture
def expired_github_user(auth_on):
    user_id = make_user("poster@example.com")
    auth._store_github(user_id, {
        "login": "poster", "token": "ghu_old", "refresh_token": "ghr_old", "scopes": "",
    })
    db.execute(
        "UPDATE users SET github_token_expires_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00Z", user_id),
    )
    return user_id


def test_expired_github_token_is_rotated_and_reused(monkeypatch, expired_github_user):
    user_id = expired_github_user
    calls = []

    def refresh(url, data):
        calls.append((url, data["grant_type"], data["refresh_token"]))
        return {"access_token": "ghu_new", "refresh_token": "ghr_new", "expires_in": 3600}

    monkeypatch.setattr(auth, "_http", refresh)

    assert auth.github_token(user_id) == "ghu_new"
    assert auth.github_token(user_id) == "ghu_new"
    assert calls == [("https://github.com/login/oauth/access_token", "refresh_token", "ghr_old")]
    stored = db.row("SELECT * FROM users WHERE id = ?", (user_id,))
    assert stored["github_login"] == "poster"
    assert stored["github_token"] not in (None, "ghu_new")
    assert stored["github_refresh_token"] not in (None, "ghr_new")

    # The next refresh uses the rotated credential, not the original one.
    db.execute("UPDATE users SET github_token_expires_at = '2000-01-01T00:00:00Z' WHERE id = ?", (user_id,))
    assert auth.github_token(user_id) == "ghu_new"
    assert calls[-1][2] == "ghr_new"


@pytest.mark.parametrize("transport_error", [False, True], ids=["provider-rejection", "transport-error"])
def test_failed_github_refresh_does_not_return_expired_token(monkeypatch, expired_github_user, transport_error):
    user_id = expired_github_user
    before = db.row("SELECT * FROM users WHERE id = ?", (user_id,))

    def refresh(url, data):
        if transport_error:
            raise auth.AuthError("provider unavailable")
        return {"error": "invalid_grant"}

    monkeypatch.setattr(auth, "_http", refresh)

    assert auth.github_token(user_id) is None
    assert db.row("SELECT * FROM users WHERE id = ?", (user_id,)) == before


def test_disconnecting_github_preserves_other_sign_in_identities(auth_on):
    user_id = make_user("poster@example.com")
    auth._store_github(user_id, {"login": "poster", "token": "ghu_token", "refresh_token": "ghr_token"})
    db.execute("INSERT INTO identities VALUES ('github', '123', ?), ('auth0', 'abc', ?)", (user_id, user_id))
    assert auth.github_token(user_id) == "ghu_token"

    auth.disconnect_github(user_id)

    assert auth.github_token(user_id) is None
    stored = db.row("SELECT * FROM users WHERE id = ?", (user_id,))
    assert all(value is None for key, value in stored.items() if key.startswith("github_"))
    assert db.rows("SELECT provider, subject FROM identities WHERE user_id = ?", (user_id,)) == [
        {"provider": "auth0", "subject": "abc"},
    ]


@contextmanager
def _browser_context(base_url="http://127.0.0.1"):
    browser = TestClient(app, base_url=base_url)
    try:
        yield browser
    finally:
        browser.close()


def _callback(client, provider, state, **params):
    return client.get(f"/api/auth/callback/{provider}", params={"code": "fake", "state": state, **params},
                      follow_redirects=False)


def _assert_rejected(response):
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?error=")
    assert auth.SESSION_COOKIE not in response.cookies


def test_oidc_callback_requires_initiating_browser(client, auth0, monkeypatch):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    provider = auth._http
    calls = []

    def record_http(*args, **kwargs):
        calls.append(args)
        return provider(*args, **kwargs)

    monkeypatch.setattr(auth, "_http", record_http)
    with _browser_context() as other:
        _assert_rejected(_callback(other, "auth0", state))
        assert other.get("/api/me").status_code == 401
    assert calls == []
    assert db.row("SELECT * FROM users WHERE email = ?", ("admin@example.com",)) is None
    # A refused callback doesn't consume the legitimate browser's transaction.
    assert _callback(client, "auth0", state).headers["location"] == "/pulls"
    assert len(calls) == 1


def test_oidc_callback_rejects_mismatched_browser_transaction(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    with _browser_context() as other:
        _sign_in(other)
        _assert_rejected(_callback(other, "auth0", state))
        assert other.get("/api/me").status_code == 401
    assert _callback(client, "auth0", state).headers["location"] == "/pulls"


def test_oidc_callback_rejects_expired_bound_transaction(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    db.execute("UPDATE login_states SET created_at = ? WHERE state = ?", ("2000-01-01T00:00:00Z", state))
    _assert_rejected(_callback(client, "auth0", state))
    assert client.get("/api/me").status_code == 401


@pytest.fixture
def github_connect(auth_on, monkeypatch):
    monkeypatch.setattr(config, "GITHUB_CLIENT_ID", "fake-client")
    monkeypatch.setattr(config, "GITHUB_CLIENT_SECRET", "fake-secret")
    calls = []

    def fake_identity(provider, code, st):
        calls.append((provider.id, code))
        return {
            "subject": "123", "email": "poster@example.com", "name": "Poster", "avatar_url": None,
            "github": {"login": "poster", "token": "fake-token", "scopes": "repo"},
        }

    monkeypatch.setattr(auth, "_github_identity", fake_identity)
    return calls


def _begin_connect(client, user_id):
    sign_in(client, user_id)
    response = client.get("/api/auth/connect/github", follow_redirects=False)
    assert response.status_code == 303
    return parse_qs(urlsplit(response.headers["location"]).query)["state"][0]


def test_github_connect_succeeds_for_original_session(client, github_connect):
    user_id = make_user("poster@example.com")
    state = _begin_connect(client, user_id)
    response = _callback(client, "github", state)
    assert response.headers["location"] == "/account"
    assert github_connect == [("github", "fake")]
    assert auth.github_token(user_id) == "fake-token"


def test_github_connect_cannot_complete_in_other_browser(client, github_connect):
    initiator = make_user("poster@example.com")
    other_user = make_user("other@example.com")
    state = _begin_connect(client, initiator)
    with _browser_context() as other:
        sign_in(other, other_user)
        _assert_rejected(_callback(other, "github", state))
    assert github_connect == []
    assert auth.github_token(initiator) is None
    assert auth.github_token(other_user) is None
    assert _callback(client, "github", state).headers["location"] == "/account"


@pytest.mark.parametrize("session_change", ["logout", "different-user", "expired", "disabled"])
def test_github_connect_requires_original_active_user(client, github_connect, session_change):
    user_id = make_user("poster@example.com")
    state = _begin_connect(client, user_id)
    if session_change == "logout":
        assert client.post("/api/auth/logout", headers=HEADERS).status_code == 200
    elif session_change == "different-user":
        sign_in(client, make_user("other@example.com"))
    elif session_change == "expired":
        db.execute("UPDATE sessions SET expires_at = ? WHERE user_id = ?", ("2000-01-01T00:00:00Z", user_id))
    else:
        db.execute("UPDATE users SET disabled = 1 WHERE id = ?", (user_id,))
    _assert_rejected(_callback(client, "github", state))
    assert github_connect == []
    assert auth.github_token(user_id) is None
    assert db.row("SELECT * FROM identities WHERE user_id = ?", (user_id,)) is None


def test_oauth_binding_cookie_is_secure_and_cleared(auth0, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_URL", "https://127.0.0.1")
    with _browser_context("https://127.0.0.1") as browser:
        response = browser.get("/api/auth/login/auth0", follow_redirects=False)
        state = parse_qs(urlsplit(response.headers["location"]).query)["state"][0]
        # The binding is distinct from the state in the authorization URL.
        binding = browser.cookies.get("__Host-prr_oauth")
        assert binding and binding != state
        cookie = response.headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie
        assert "path=/" in cookie and "max-age=600" in cookie and "domain=" not in cookie
        auth0["nonce"] = db.row("SELECT nonce FROM login_states WHERE state = ?", (state,))["nonce"]
        assert _callback(browser, "auth0", state).headers["location"] == "/"
        assert browser.cookies.get("__Host-prr_oauth") is None
        assert browser.cookies.get(auth.SESSION_COOKIE)


def test_oauth_callback_rejects_state_as_cookie(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    with _browser_context() as other:
        other.cookies.set(auth.OAUTH_COOKIE, state)
        _assert_rejected(_callback(other, "auth0", state))
    assert _callback(client, "auth0", state).headers["location"] == "/pulls"


def test_consumed_oauth_state_cannot_be_replayed_with_old_binding(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    binding = client.cookies.get(auth.OAUTH_COOKIE)
    assert binding
    assert _callback(client, "auth0", state).headers["location"] == "/pulls"
    assert client.cookies.get(auth.OAUTH_COOKIE) is None
    client.cookies.set(auth.OAUTH_COOKIE, binding)
    _assert_rejected(_callback(client, "auth0", state))


def test_oauth_cancel_clears_only_matching_flow(client, auth0):
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    binding = client.cookies.get(auth.OAUTH_COOKIE)
    assert binding
    with _browser_context() as other:
        _assert_rejected(_callback(other, "auth0", state, error="access_denied"))
    assert db.row("SELECT state FROM login_states WHERE state = ?", (state,)) is not None
    _assert_rejected(_callback(client, "auth0", state, error="access_denied"))
    assert client.cookies.get(auth.OAUTH_COOKIE) is None
    assert db.row("SELECT state FROM login_states WHERE state = ?", (state,)) is None


def test_latest_sign_in_attempt_replaces_old_browser_binding(client, auth0):
    old_state, _, _ = _sign_in(client)
    state, nonce, _ = _sign_in(client)
    auth0["nonce"] = nonce
    _assert_rejected(_callback(client, "auth0", old_state))
    assert _callback(client, "auth0", state).headers["location"] == "/pulls"
