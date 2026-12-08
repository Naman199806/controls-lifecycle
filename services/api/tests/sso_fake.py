"""A fake identity provider for SSO tests (brief 111). No network.

It plays both Supabase Auth and the company IdP: ``sign_in_sso`` returns the access token Supabase would
issue after an OIDC round trip with Microsoft Entra ID (``azure``) or Google Workspace (``google``);
``sign_in_password`` returns the token of an email/password sign-in. Tokens are HS256 with the test secret,
shaped like real Supabase access tokens (sub, aud, exp, email, amr, app_metadata.provider(s), tenant_id).
``follow`` checks an authorize URL the way Supabase would (known provider, hints present) and signs in.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

SECRET = "sso-test-secret-not-real"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def mint(claims: dict, secret: str = SECRET) -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    sig = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


@dataclass
class FakeIdentityProvider:
    tenant_id: str
    scopes: tuple[str, ...] = ("plant:read", "plant:write")
    secret: str = SECRET
    users: dict[str, str] = field(default_factory=dict)          # email -> sub (stable per address)
    linked: dict[str, set[str]] = field(default_factory=dict)    # email -> providers linked to the user

    def _sub(self, email: str) -> str:
        return self.users.setdefault(email.lower(), str(uuid.uuid4()))

    def _token(self, email: str, method: str, provider: str, ttl: int = 3600) -> str:
        links = self.linked.setdefault(email.lower(), set())
        links.add(provider)
        now = int(time.time())
        return mint({
            "sub": self._sub(email), "aud": "authenticated", "role": "authenticated", "exp": now + ttl,
            "iat": now, "email": email, "amr": [{"method": method, "timestamp": now}],
            "app_metadata": {"provider": sorted(links)[0], "providers": sorted(links),
                             "tenant_id": self.tenant_id, "scopes": list(self.scopes)},
            "user_metadata": {"email": email},
        }, self.secret)

    def sign_in_password(self, email: str) -> str:
        return self._token(email, "password", "email")

    def sign_in_sso(self, email: str, provider: str) -> str:
        assert provider in ("azure", "google")
        return self._token(email, "oauth", provider)

    def follow(self, authorize_url: str, email: str) -> str:
        """What happens after the browser goes to Supabase's /authorize: the IdP signs the user in."""
        u = urlparse(authorize_url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        assert u.path.endswith("/auth/v1/authorize"), u.path
        provider = q["provider"]
        hint = q.get("domain_hint") if provider == "azure" else q.get("hd")
        assert hint and email.lower().endswith("@" + hint), "the IdP only signs in users of the hinted domain"
        return self.sign_in_sso(email, provider)
