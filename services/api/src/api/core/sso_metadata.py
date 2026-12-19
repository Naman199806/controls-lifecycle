"""SAML and OIDC identity-provider metadata (brief 276): Microsoft Entra ID and Okta.

An admin pastes (or uploads) the metadata their identity provider gives them. We read it, check it, and show back
what we understood, so a wrong paste is caught before anyone is locked out. Supabase Auth runs the actual SAML or
OIDC sign-in; this module never sees a password or an assertion.

* SAML: the IdP's ``EntityDescriptor`` XML. Parsed with ``defusedxml`` only (untrusted input), size-capped, https
  endpoints only, and every signing certificate is reduced to a SHA-256 fingerprint for the admin to compare with
  the one in their IdP console.
* OIDC: the ``.well-known/openid-configuration`` document. Issuer and endpoints must be https and on one host
  family (the issuer's), so a pasted document cannot point sign-in at someone else's server.

Nothing here makes a network call.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urlparse

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

MAX_METADATA_BYTES = 512 * 1024
NS_MD = "urn:oasis:names:tc:SAML:2.0:metadata"
NS_DS = "http://www.w3.org/2000/09/xmldsig#"
BINDING_REDIRECT = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
BINDING_POST = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"

#: Where each supported identity provider publishes its metadata, for the setup instructions.
ENTRA_OIDC_DISCOVERY = "https://login.microsoftonline.com/{tenant}/v2.0/.well-known/openid-configuration"
OKTA_OIDC_DISCOVERY = "https://{domain}/.well-known/openid-configuration"
_GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_OKTA_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.(okta\.com|oktapreview\.com|okta-emea\.com)$")


class MetadataError(ValueError):
    """The metadata is not usable; the message is safe to show the admin."""


@dataclass(frozen=True)
class SamlIdp:
    vendor: str                      # "entra" | "okta" | "other"
    entity_id: str
    sso_url: str
    sso_binding: str
    logout_url: str | None
    cert_sha256: tuple[str, ...]     # colon-less upper-case hex of each signing certificate (DER)


@dataclass(frozen=True)
class OidcIdp:
    vendor: str
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str


def _https(url: str, what: str) -> str:
    u = urlparse((url or "").strip())
    if u.scheme != "https" or not u.hostname:
        raise MetadataError(f"{what} must be an https URL")
    return url.strip()


def _vendor(*urls: str) -> str:
    hosts = " ".join((urlparse(u).hostname or "").lower() for u in urls)
    if "login.microsoftonline.com" in hosts or "sts.windows.net" in hosts:
        return "entra"
    if "okta.com" in hosts or "oktapreview.com" in hosts or "okta-emea.com" in hosts:
        return "okta"
    return "other"


def parse_saml_metadata(xml: bytes | str) -> SamlIdp:
    raw = xml.encode() if isinstance(xml, str) else xml
    if len(raw) > MAX_METADATA_BYTES:
        raise MetadataError("metadata file is too large")
    try:
        root = SafeET.fromstring(raw)
    except (DefusedXmlException, SafeET.ParseError, ValueError) as e:
        raise MetadataError("metadata is not valid, safe XML") from e
    ed = root if root.tag == f"{{{NS_MD}}}EntityDescriptor" else root.find(f"{{{NS_MD}}}EntityDescriptor")
    if ed is None:
        raise MetadataError("no EntityDescriptor in the metadata")
    entity_id = (ed.get("entityID") or "").strip()
    idp = ed.find(f"{{{NS_MD}}}IDPSSODescriptor")
    if not entity_id or idp is None:
        raise MetadataError("this is not an identity provider's metadata (no IDPSSODescriptor)")
    sso = {e.get("Binding"): e.get("Location") for e in idp.findall(f"{{{NS_MD}}}SingleSignOnService")}
    binding = BINDING_REDIRECT if BINDING_REDIRECT in sso else BINDING_POST if BINDING_POST in sso else None
    if binding is None:
        raise MetadataError("the identity provider offers no HTTP-Redirect or HTTP-POST sign-in endpoint")
    sso_url = _https(sso[binding] or "", "the sign-in URL")
    slo = next((e.get("Location") for e in idp.findall(f"{{{NS_MD}}}SingleLogoutService") if e.get("Location")), None)
    logout = _https(slo, "the sign-out URL") if slo else None
    certs: list[str] = []
    for kd in idp.findall(f"{{{NS_MD}}}KeyDescriptor"):
        if kd.get("use") not in (None, "signing"):
            continue
        for c in kd.iter(f"{{{NS_DS}}}X509Certificate"):
            try:
                der = base64.b64decode("".join((c.text or "").split()), validate=True)
            except (binascii.Error, ValueError) as e:
                raise MetadataError("a signing certificate is not valid base64") from e
            if len(der) < 16:
                raise MetadataError("a signing certificate is empty")
            certs.append(hashlib.sha256(der).hexdigest().upper())
    if not certs:
        raise MetadataError("no signing certificate in the metadata; assertions could not be verified")
    return SamlIdp(_vendor(entity_id, sso_url), entity_id, sso_url, binding, logout, tuple(certs))


def parse_oidc_discovery(doc: object) -> OidcIdp:
    if not isinstance(doc, dict):
        raise MetadataError("the OpenID configuration must be a JSON object")
    fields = {}
    for key, label in (("issuer", "issuer"), ("authorization_endpoint", "authorization endpoint"),
                       ("token_endpoint", "token endpoint"), ("jwks_uri", "key set (jwks_uri)")):
        v = doc.get(key)
        if not isinstance(v, str):
            raise MetadataError(f"the OpenID configuration has no {label}")
        fields[key] = _https(v, f"the {label}")
    issuer_host = urlparse(fields["issuer"]).hostname or ""
    for key in ("authorization_endpoint", "token_endpoint"):
        host = urlparse(fields[key]).hostname or ""
        if host != issuer_host and not _same_family(issuer_host, host):
            raise MetadataError(f"the {key.replace('_', ' ')} is on a different host than the issuer")
    return OidcIdp(_vendor(fields["issuer"]), fields["issuer"], fields["authorization_endpoint"],
                   fields["token_endpoint"], fields["jwks_uri"])


def _same_family(a: str, b: str) -> bool:
    """Entra's issuer is login.microsoftonline.com and sts.windows.net: both Microsoft; otherwise same host only."""
    ms = {"login.microsoftonline.com", "sts.windows.net", "login.windows.net"}
    return a in ms and b in ms


def oidc_discovery_url(vendor: str, value: str) -> str:
    """The URL to open for ``value`` (Entra directory id, or Okta domain)."""
    if vendor == "entra":
        if not _GUID.match(value):
            raise MetadataError("the Entra directory (tenant) id is a GUID like 11111111-2222-3333-4444-555555555555")
        return ENTRA_OIDC_DISCOVERY.format(tenant=value.lower())
    if vendor == "okta":
        d = value.strip().lower()
        if not _OKTA_DOMAIN.match(d):
            raise MetadataError("the Okta domain looks like yourcompany.okta.com")
        return OKTA_OIDC_DISCOVERY.format(domain=d)
    raise MetadataError("vendor must be entra or okta")


def service_provider_details(supabase_url: str, sso_provider_id: str) -> dict[str, str]:
    """What the admin enters in Entra ID or Okta (Supabase Auth is the SAML service provider)."""
    base = supabase_url.rstrip("/")
    return {"entity_id": f"{base}/auth/v1/sso/saml/metadata", "acs_url": f"{base}/auth/v1/sso/saml/acs",
            "metadata_url": f"{base}/auth/v1/sso/saml/metadata?download=true",
            "name_id_format": "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
            "attribute_email": "email", "attribute_groups": "groups", "sso_provider_id": sso_provider_id}


__all__ = ["MAX_METADATA_BYTES", "MetadataError", "OidcIdp", "SamlIdp", "oidc_discovery_url", "parse_oidc_discovery",
           "parse_saml_metadata", "service_provider_details"]
