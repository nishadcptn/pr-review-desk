"""Signing in with OpenID Connect and GitHub, against fake providers."""

import base64
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from app import auth, config, db
from tests.conftest import HEADERS, make_user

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
