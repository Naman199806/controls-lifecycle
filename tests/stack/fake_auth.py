"""A stand-in for Supabase Auth (GoTrue) for the real-stack tests. Test-only; never deployed.

Everything else in the stack job is real: Postgres with the migrations, the API (JWT checked by
``api.core.auth`` with an HS256 secret), inline jobs on the worker code, and the built web app using
``@supabase/ssr``. Only the sign-in service is replaced, because Supabase Auth cannot run on a CI runner
without the whole Supabase stack. It speaks the small part of the GoTrue HTTP API the web app uses:

  POST /auth/v1/otp                         magic link requested (PKCE: code_challenge stored)
  GET  /auth/v1/verify?token=..&redirect_to the link in the "email": redirects to redirect_to?code=..
  POST /auth/v1/token?grant_type=pkce       {auth_code, code_verifier} -> session
  POST /auth/v1/token?grant_type=refresh_token
  GET  /auth/v1/user                        Authorization: Bearer <access token>
  POST /auth/v1/logout
  GET  /_test/magic-link?email=..           test mailbox: the last link sent to that address

Only addresses in the user table can sign in; access tokens carry ``app_metadata.tenant_id`` and
``app_metadata.scopes`` like a real Racklore user. The secret comes from the environment
(``SUPABASE_JWT_SECRET``), generated per run by ``stack.py``: there is no secret in the repo.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

ACCESS_TTL = 3600


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str
    tenant_id: str
    scopes: tuple[str, ...]
    name: str = ""            # shown as the person's name (user_metadata.full_name), like a real account's profile


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_hs256(claims: dict, secret: str) -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


def verify_hs256(token: str, secret: str) -> dict | None:
    try:
        head, body, sig = token.split(".")
        want = hmac.new(secret.encode(), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64(want), sig):
            return None
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, json.JSONDecodeError):
        return None
    return claims if claims.get("exp", 0) > time.time() else None


def challenge_matches(verifier: str, challenge: str, method: str) -> bool:
    if method.lower() == "plain":
        return hmac.compare_digest(verifier, challenge)
    return hmac.compare_digest(_b64(hashlib.sha256(verifier.encode("ascii")).digest()), challenge)


@dataclass
class AuthState:
    secret: str
    users: dict[str, AuthUser]                                   # by lower-case email
    base_url: str = ""
    tokens: dict[str, tuple[str, str, str]] = field(default_factory=dict)   # otp token -> (email, challenge, method)
    codes: dict[str, tuple[str, str, str]] = field(default_factory=dict)    # auth code -> (email, challenge, method)
    refresh: dict[str, str] = field(default_factory=dict)                   # refresh token -> email
    mailbox: dict[str, str] = field(default_factory=dict)                   # email -> last magic link
    lock: threading.Lock = field(default_factory=threading.Lock)

    @staticmethod
    def app_metadata(u: AuthUser) -> dict:
        """A person who just signed up has neither a company nor scopes in the token (brief 325)."""
        if not u.tenant_id:
            return {"provider": "email"}
        return {"provider": "email", "tenant_id": u.tenant_id, "scopes": list(u.scopes)}

    @staticmethod
    def metadata(u: AuthUser) -> dict:
        return {"full_name": u.name} if u.name else {}

    def user_json(self, u: AuthUser) -> dict:
        return {"id": u.id, "aud": "authenticated", "role": "authenticated", "email": u.email,
                "email_confirmed_at": "2026-01-01T00:00:00Z", "confirmed_at": "2026-01-01T00:00:00Z",
                "app_metadata": {**self.app_metadata(u), "providers": ["email"]},
                "user_metadata": self.metadata(u), "identities": [], "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z"}

    def session(self, u: AuthUser) -> dict:
        now = int(time.time())
        claims = {"sub": u.id, "aud": "authenticated", "role": "authenticated", "email": u.email,
                  "iat": now, "exp": now + ACCESS_TTL, "amr": [{"method": "otp", "timestamp": now}],
                  "app_metadata": self.app_metadata(u),
                  "user_metadata": self.metadata(u), "session_id": secrets.token_hex(8)}
        refresh = secrets.token_urlsafe(24)
        with self.lock:
            self.refresh[refresh] = u.email
        return {"access_token": sign_hs256(claims, self.secret), "token_type": "bearer", "expires_in": ACCESS_TTL,
                "expires_at": now + ACCESS_TTL, "refresh_token": refresh, "user": self.user_json(u)}


def _with_query(url: str, **params: str) -> str:
    parts = urlsplit(url)
    query = parts.query + ("&" if parts.query else "") + urlencode(params)
    return urlunsplit(parts._replace(query=query))


def make_handler(state: AuthState):
    class Handler(BaseHTTPRequestHandler):
        server_version = "fake-supabase-auth"

        def log_message(self, fmt, *args):  # quiet: no tokens or emails in CI logs
            pass

        # ---- plumbing ------------------------------------------------------------------------------
        def _cors(self):
            origin = self.headers.get("Origin")
            self.send_header("Access-Control-Allow-Origin", origin or "*")
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers",
                             self.headers.get("Access-Control-Request-Headers") or "*")
            self.send_header("Vary", "Origin")

        def _json(self, status: int, body: dict | None = None):
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            self._cors()
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status: int, code: str, msg: str):
            self._json(status, {"code": status, "error_code": code, "msg": msg,
                                "error": code, "error_description": msg})

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                data = json.loads(self.rfile.read(n))
            except json.JSONDecodeError:
                return {}
            return data if isinstance(data, dict) else {}

        def _route(self):
            parts = urlsplit(self.path)
            return parts.path.rstrip("/"), {k: v[0] for k, v in parse_qs(parts.query).items()}

        def _bearer_user(self) -> AuthUser | None:
            scheme, _, token = (self.headers.get("Authorization") or "").partition(" ")
            claims = verify_hs256(token.strip(), state.secret) if scheme.lower() == "bearer" else None
            if not claims:
                return None
            return state.users.get(str(claims.get("email", "")).lower())

        # ---- verbs ---------------------------------------------------------------------------------
        def do_OPTIONS(self):
            self._json(204)

        def do_GET(self):
            path, q = self._route()
            if path == "/health" or path == "/auth/v1/health":
                return self._json(200, {"name": "fake-supabase-auth"})
            if path == "/auth/v1/settings":
                return self._json(200, {"external": {"email": True}, "disable_signup": True, "autoconfirm": True})
            if path == "/auth/v1/user":
                u = self._bearer_user()
                return self._json(200, state.user_json(u)) if u else self._error(401, "bad_jwt", "invalid JWT")
            if path == "/auth/v1/verify":
                with state.lock:
                    pending = state.tokens.pop(q.get("token", ""), None)
                redirect = q.get("redirect_to") or "/"
                if pending is None:
                    target = _with_query(redirect, error="access_denied", error_code="otp_expired",
                                         error_description="Email link is invalid or has expired")
                else:
                    code = secrets.token_urlsafe(24)
                    with state.lock:
                        state.codes[code] = pending
                    target = _with_query(redirect, code=code)
                self.send_response(303)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            if path == "/_test/magic-link":
                link = state.mailbox.get(q.get("email", "").lower())
                return self._json(200, {"link": link}) if link else self._error(404, "no_mail", "no link sent")
            return self._error(404, "not_found", "not found")

        def do_POST(self):
            path, q = self._route()
            body = self._body()
            if path == "/auth/v1/otp":
                email = str(body.get("email", "")).strip().lower()
                if email not in state.users:
                    return self._error(422, "otp_disabled", "Signups not allowed for otp")
                token = secrets.token_urlsafe(24)
                challenge = str(body.get("code_challenge") or "")
                method = str(body.get("code_challenge_method") or "s256")
                redirect = self.headers.get("X-Redirect-To") or q.get("redirect_to") or ""
                with state.lock:
                    state.tokens[token] = (email, challenge, method)
                    state.mailbox[email] = (f"{state.base_url}/auth/v1/verify?"
                                            + urlencode({"token": token, "type": "magiclink", "redirect_to": redirect}))
                return self._json(200, {})
            if path == "/auth/v1/token":
                grant = q.get("grant_type", "")
                if grant == "pkce":
                    with state.lock:
                        pending = state.codes.pop(str(body.get("auth_code", "")), None)
                    if pending is None:
                        return self._error(404, "flow_state_not_found", "invalid flow state")
                    email, challenge, method = pending
                    if challenge and not challenge_matches(str(body.get("code_verifier", "")), challenge, method):
                        return self._error(403, "bad_code_verifier", "code challenge does not match")
                    return self._json(200, state.session(state.users[email]))
                if grant == "refresh_token":
                    with state.lock:
                        email = state.refresh.pop(str(body.get("refresh_token", "")), None)
                    if email is None:
                        return self._error(400, "refresh_token_not_found", "Invalid Refresh Token")
                    return self._json(200, state.session(state.users[email]))
                return self._error(400, "unsupported_grant_type", "unsupported grant type")
            if path == "/auth/v1/logout":
                return self._json(204)
            return self._error(404, "not_found", "not found")

    return Handler


def serve(state: AuthState, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """Start the server on a daemon thread; ``state.base_url`` is set to where it listens."""
    httpd = ThreadingHTTPServer((host, port), make_handler(state))
    state.base_url = f"http://{host}:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, daemon=True, name="fake-auth").start()
    return httpd
