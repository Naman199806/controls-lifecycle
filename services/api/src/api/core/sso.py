"""Single sign-on (brief 111): OpenID Connect through Supabase Auth, per tenant.

Supabase Auth runs the OIDC flow with the company's identity provider (Microsoft Entra ID is Supabase's
``azure`` provider, Google Workspace its ``google`` provider) and issues the same Supabase JWT the API
already verifies (core/auth.py). This module adds three things around that flow:

1. Discovery: an email's domain -> the tenant's provider, and the Supabase ``/auth/v1/authorize`` URL that
   starts the sign-in (with ``domain_hint`` / ``hd`` and ``login_hint`` so the user lands on their
   company's sign-in page). Discovery never reveals which tenant owns a domain.
2. Enforcement: when a tenant turns on "SSO required", a JWT from email/password sign-in (or from another
   provider, or for an address outside the tenant's domain) is refused with 401 ``sso_required``. With SSO
   off, email sign-in keeps working exactly as before.
3. A short per-process cache of each tenant's policy (``CachedPolicyLookup``, 30 s), so the check costs
   one indexed read per tenant per 30 s, not one per request. Turning SSO on takes effect within 30 s.

What the token tells us (Supabase access token claims):
  ``amr``                      how this session signed in: ``[{"method": "oauth"}]`` after OIDC,
                               ``password`` / ``otp`` / ``magiclink`` for email sign-in.
  ``app_metadata.providers``   the identities linked to the user (``email``, ``azure``, ``google``).
  ``email``                    the address the provider asserted.
Nothing here calls the network; tests use a fake identity provider that mints these tokens.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlencode

log = logging.getLogger("api.sso")

#: Supabase Auth provider id -> full name shown to admins and on the sign-in page.
PROVIDERS: dict[str, str] = {"azure": "Microsoft Entra ID", "google": "Google Workspace",
                             "saml": "SAML 2.0 (Entra ID, Okta, other)", "oidc": "OpenID Connect (Okta, other)"}
#: Providers registered in Supabase Auth as "SSO providers": their identity shows up as ``sso:<provider id>``.
ENTERPRISE_PROVIDERS = frozenset({"saml", "oidc"})
#: ``amr`` methods that mean "signed in through an identity provider".
SSO_METHODS = frozenset({"oauth", "sso/saml", "sso/oidc"})
POLICY_TTL_SECONDS = 30.0
POLICY_CACHE_MAX = 10_000
SCOPES = "openid email profile"


@dataclass(frozen=True)
class SsoPolicy:
    provider: str
    domain: str
    enforced: bool


class PolicyLookup(Protocol):
    def __call__(self, tenant_id: str) -> SsoPolicy | None: ...


@dataclass(frozen=True)
class Identity:
    """How one access token signed in."""
    methods: frozenset[str]
    providers: frozenset[str]
    email: str | None

    @property
    def via_sso(self) -> bool:
        return bool(self.methods & SSO_METHODS)

    @property
    def domain(self) -> str | None:
        if not self.email or "@" not in self.email:
            return None
        return self.email.rpartition("@")[2].strip().lower().rstrip(".") or None


def identity_from_claims(claims: dict) -> Identity:
    methods: set[str] = set()
    amr = claims.get("amr")
    if isinstance(amr, list):
        for item in amr:
            if isinstance(item, dict) and isinstance(item.get("method"), str):
                methods.add(item["method"])
            elif isinstance(item, str):                 # RFC 8176 form: a list of strings
                methods.add(item)
    meta = claims.get("app_metadata") if isinstance(claims.get("app_metadata"), dict) else {}
    providers = {p for p in (meta.get("providers") or []) if isinstance(p, str)}
    if isinstance(meta.get("provider"), str):
        providers.add(meta["provider"])
    email = claims.get("email") if isinstance(claims.get("email"), str) else None
    return Identity(frozenset(methods), frozenset(providers), email.strip().lower() if email else None)


def check(identity: Identity, policy: SsoPolicy | None) -> str | None:
    """None when the session may proceed; otherwise a log-safe reason. Only an enforced policy refuses."""
    if policy is None or not policy.enforced:
        return None
    if not identity.via_sso:
        return "sso required: session did not sign in through the identity provider"
    if policy.provider in ENTERPRISE_PROVIDERS:
        if not any(p.startswith("sso:") for p in identity.providers):
            return "sso required: wrong identity provider"
    elif policy.provider not in identity.providers:
        return "sso required: wrong identity provider"
    if identity.domain != policy.domain:
        return "sso required: email outside the organization's domain"
    return None


def authorize_url(supabase_url: str, provider: str, *, domain: str, email: str | None = None,
                  redirect_to: str | None = None) -> str:
    """Supabase's OIDC start URL for this provider. Extra query parameters are forwarded to the provider:
    ``domain_hint`` (Entra ID) and ``hd`` (Google Workspace) send the user straight to the company tenant,
    ``login_hint`` pre-fills the address. Supabase checks ``redirect_to`` against its own allow list."""
    if provider not in PROVIDERS or provider in ENTERPRISE_PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}")
    params: dict[str, str] = {"provider": provider, "scopes": SCOPES}
    if redirect_to:
        params["redirect_to"] = redirect_to
    if provider == "azure":
        params["domain_hint"] = domain
    else:
        params["hd"] = domain
    if email:
        params["login_hint"] = email
    return f"{supabase_url.rstrip('/')}/auth/v1/authorize?{urlencode(params)}"


def enterprise_start(supabase_url: str, domain: str, *, redirect_to: str | None = None) -> tuple[str, dict]:
    """SAML / OIDC through Supabase "SSO providers": POST this body to this URL and follow the ``url`` in the
    reply. The provider is found from the email domain, so one call works for Entra ID or Okta alike."""
    body: dict = {"domain": domain}
    if redirect_to:
        body["redirect_to"] = redirect_to
    return f"{supabase_url.rstrip('/')}/auth/v1/sso", body


def supabase_url_from_env(env=None) -> str | None:
    e = os.environ if env is None else env
    return (e.get("SUPABASE_URL") or e.get("NEXT_PUBLIC_SUPABASE_URL") or "").strip() or None


class CachedPolicyLookup:
    """Wrap a loader (tenant_id -> policy) with a small TTL cache. Thread-safe; bounded size."""

    def __init__(self, loader: Callable[[str], SsoPolicy | None], ttl: float = POLICY_TTL_SECONDS,
                 clock: Callable[[], float] = time.monotonic, max_size: int = POLICY_CACHE_MAX):
        self._loader, self._ttl, self._clock, self._max = loader, ttl, clock, max_size
        self._cache: dict[str, tuple[float, SsoPolicy | None]] = {}
        self._lock = threading.Lock()

    def __call__(self, tenant_id: str) -> SsoPolicy | None:
        now = self._clock()
        with self._lock:
            hit = self._cache.get(tenant_id)
            if hit is not None and hit[0] > now:
                return hit[1]
        policy = self._loader(tenant_id)
        with self._lock:
            if len(self._cache) >= self._max:
                self._cache.clear()
            self._cache[tenant_id] = (now + self._ttl, policy)
        return policy

    def invalidate(self, tenant_id: str | None = None) -> None:
        with self._lock:
            if tenant_id is None:
                self._cache.clear()
            else:
                self._cache.pop(tenant_id, None)


def store_policy_loader(engine) -> Callable[[str], SsoPolicy | None]:
    """tenant_id -> policy, read with the service role (RLS would need a member)."""

    def load(tenant_id: str) -> SsoPolicy | None:
        from uuid import UUID

        from store import service_session
        from store import tenant_admin

        try:
            tid = UUID(str(tenant_id))
        except ValueError:
            return None
        with service_session(engine) as s:
            p = tenant_admin.sso_policy(s, tid)
        return SsoPolicy(p.provider, p.domain, p.enforced) if p is not None else None

    return load


_lookups: dict[str, CachedPolicyLookup] = {}
_lookups_lock = threading.Lock()


def policy_lookup_for_url(url: str) -> CachedPolicyLookup:
    """One cached lookup per DATABASE_URL for the process (like the persistent key store)."""
    with _lookups_lock:
        if url not in _lookups:
            from store import make_engine

            _lookups[url] = CachedPolicyLookup(store_policy_loader(make_engine(url)))
        return _lookups[url]


def invalidate_cached_policy(tenant_id: str) -> None:
    """Called after an admin changes the tenant's SSO settings, so this instance applies them at once."""
    with _lookups_lock:
        lookups = list(_lookups.values())
    for lk in lookups:
        lk.invalidate(tenant_id)


__all__ = ["ENTERPRISE_PROVIDERS", "enterprise_start", "CachedPolicyLookup", "Identity", "POLICY_TTL_SECONDS", "PROVIDERS", "PolicyLookup", "SSO_METHODS",
           "SsoPolicy", "authorize_url", "check", "identity_from_claims", "invalidate_cached_policy",
           "policy_lookup_for_url", "store_policy_loader", "supabase_url_from_env"]
