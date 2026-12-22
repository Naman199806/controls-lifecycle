"""The stack job's sign-in stand-in speaks enough GoTrue for @supabase/ssr, and its tokens pass the real API check."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_auth import AuthState, AuthUser, serve, sign_hs256, verify_hs256  # noqa: E402

USER = AuthUser(id="11111111-1111-4111-8111-111111111111", email="demo@lakeside.example",
                tenant_id="22222222-2222-4222-8222-222222222222", scopes=("plant:read", "plant:write"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _call(method, url, body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


@pytest.fixture
def auth():
    state = AuthState(secret=secrets.token_hex(32), users={USER.email: USER})
    httpd = serve(state)
    yield state
    httpd.shutdown()


def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _sign_in(auth, verifier, challenge, redirect="http://web.test/auth/callback?next=%2Fplants"):
    status, _, _ = _call("POST", f"{auth.base_url}/auth/v1/otp?redirect_to={quote(redirect, safe='')}",
                         {"email": USER.email.upper(), "code_challenge": challenge, "code_challenge_method": "s256"})
    assert status == 200
    status, _, body = _call("GET", f"{auth.base_url}/_test/magic-link?email={USER.email}")
    link = json.loads(body)["link"]
    status, headers, _ = _call("GET", link)
    assert status == 303
    return headers["Location"]


def test_magic_link_pkce_session_and_user(auth):
    verifier, challenge = _pkce()
    location = _sign_in(auth, verifier, challenge)
    assert location.startswith("http://web.test/auth/callback?next=%2Fplants&code=")
    code = parse_qs(urlsplit(location).query)["code"][0]

    status, _, body = _call("POST", f"{auth.base_url}/auth/v1/token?grant_type=pkce",
                            {"auth_code": code, "code_verifier": verifier})
    assert status == 200
    session = json.loads(body)
    claims = verify_hs256(session["access_token"], auth.secret)
    assert claims["sub"] == USER.id and claims["aud"] == "authenticated"
    assert claims["app_metadata"]["tenant_id"] == USER.tenant_id

    status, _, body = _call("GET", f"{auth.base_url}/auth/v1/user",
                            headers={"Authorization": f"Bearer {session['access_token']}"})
    assert status == 200 and json.loads(body)["email"] == USER.email

    # the code is single use; refresh rotates
    assert _call("POST", f"{auth.base_url}/auth/v1/token?grant_type=pkce",
                 {"auth_code": code, "code_verifier": verifier})[0] == 404
    status, _, body = _call("POST", f"{auth.base_url}/auth/v1/token?grant_type=refresh_token",
                            {"refresh_token": session["refresh_token"]})
    assert status == 200 and json.loads(body)["refresh_token"] != session["refresh_token"]


def test_wrong_verifier_unknown_user_and_bad_token_are_refused(auth):
    verifier, challenge = _pkce()
    code = parse_qs(urlsplit(_sign_in(auth, verifier, challenge)).query)["code"][0]
    assert _call("POST", f"{auth.base_url}/auth/v1/token?grant_type=pkce",
                 {"auth_code": code, "code_verifier": "not-the-verifier"})[0] == 403
    assert _call("POST", f"{auth.base_url}/auth/v1/otp", {"email": "stranger@example.com"})[0] == 422
    forged = sign_hs256({"sub": USER.id, "email": USER.email, "exp": 9_999_999_999}, "another-secret")
    assert _call("GET", f"{auth.base_url}/auth/v1/user", headers={"Authorization": f"Bearer {forged}"})[0] == 401
    status, headers, _ = _call("GET", f"{auth.base_url}/auth/v1/verify?token=used-or-unknown&redirect_to=http://web.test/cb")
    assert status == 303 and "error=access_denied" in headers["Location"]


def test_cors_preflight_allows_the_web_origin(auth):
    status, headers, _ = _call("OPTIONS", f"{auth.base_url}/auth/v1/otp",
                               headers={"Origin": "http://localhost:3166",
                                        "Access-Control-Request-Headers": "apikey,x-client-info,content-type"})
    assert status == 204
    assert headers["Access-Control-Allow-Origin"] == "http://localhost:3166"
    assert "apikey" in headers["Access-Control-Allow-Headers"]


def test_token_passes_the_real_api_check(auth):
    api_auth = pytest.importorskip("api.core.auth")
    session = auth.session(USER)
    authn = api_auth.Authenticator(api_auth.AuthConfig(app_env="test", jwt_secret=auth.secret))

    class _Req:
        headers = {"authorization": f"Bearer {session['access_token']}"}

    p = authn.authenticate(_Req())
    assert (p.kind, p.user_id, p.tenant_id) == ("user", USER.id, USER.tenant_id)
    assert p.has_scope("plant:write") and not p.has_scope("oem:write")


def test_a_named_person_carries_their_name_like_a_real_profile():
    """The web shows a person by user_metadata.full_name (else the part of the email before the @)."""
    named = AuthUser(id=USER.id, email=USER.email, tenant_id=USER.tenant_id, scopes=USER.scopes, name="Lena Brandt")
    state = AuthState(secret="s" * 32, users={named.email: named, "plain@lakeside.example": AuthUser(
        id=USER.id, email="plain@lakeside.example", tenant_id=USER.tenant_id, scopes=USER.scopes)})
    assert state.user_json(named)["user_metadata"] == {"full_name": "Lena Brandt"}
    assert verify_hs256(state.session(named)["access_token"], state.secret)["user_metadata"] == {"full_name": "Lena Brandt"}
    assert state.user_json(state.users["plain@lakeside.example"])["user_metadata"] == {}


def test_a_person_who_just_signed_up_has_no_company_and_no_scopes_in_the_token():
    """Brief 325: what Supabase sends for a new account. The API must work it out from the database."""
    new = AuthUser(id="33333333-3333-4333-8333-333333333333", email="sample.admin@sample-juice.example",
                   tenant_id="", scopes=())
    state = AuthState(secret=secrets.token_hex(32), users={new.email: new})
    claims = verify_hs256(state.session(new)["access_token"], state.secret)
    assert claims["app_metadata"] == {"provider": "email"}
