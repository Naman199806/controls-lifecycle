"""A mock enterprise IdP for SSO tests (brief 276): Entra ID and Okta flavoured SAML metadata, OIDC discovery
documents, and the tokens Supabase Auth issues after a SAML or OIDC round trip. No network, no real certificates
(the 'certificate' is random bytes: parsing only fingerprints it)."""
from __future__ import annotations

import base64
import hashlib

from sso_fake import FakeIdentityProvider

FAKE_DER = hashlib.sha256(b"mock-idp-signing-cert").digest() * 4          # 128 synthetic bytes
FAKE_CERT_B64 = base64.b64encode(FAKE_DER).decode()
FAKE_CERT_SHA256 = hashlib.sha256(FAKE_DER).hexdigest().upper()
ENTRA_TENANT = "11111111-2222-3333-4444-555555555555"

_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{entity}">
  <IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
    <KeyDescriptor use="signing"><KeyInfo xmlns="http://www.w3.org/2000/09/xmldsig#"><X509Data>
      <X509Certificate>{cert}</X509Certificate></X509Data></KeyInfo></KeyDescriptor>
    <SingleLogoutService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="{logout}"/>
    <SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="{post}"/>
    <SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="{redirect}"/>
  </IDPSSODescriptor>
</EntityDescriptor>"""


def entra_saml_metadata(cert: str = FAKE_CERT_B64) -> str:
    base = f"https://login.microsoftonline.com/{ENTRA_TENANT}/saml2"
    return _TEMPLATE.format(entity=f"https://sts.windows.net/{ENTRA_TENANT}/", cert=cert, logout=base, post=base,
                            redirect=base)


def okta_saml_metadata(cert: str = FAKE_CERT_B64) -> str:
    return _TEMPLATE.format(entity="http://www.okta.com/exk1abcdEXAMPLE", cert=cert,
                            logout="https://plant-example.okta.com/app/x/exk1abcdEXAMPLE/slo/saml",
                            post="https://plant-example.okta.com/app/x/exk1abcdEXAMPLE/sso/saml",
                            redirect="https://plant-example.okta.com/app/x/exk1abcdEXAMPLE/sso/saml")


def entra_oidc_discovery() -> dict:
    b = f"https://login.microsoftonline.com/{ENTRA_TENANT}"
    return {"issuer": f"{b}/v2.0", "authorization_endpoint": f"{b}/oauth2/v2.0/authorize",
            "token_endpoint": f"{b}/oauth2/v2.0/token", "jwks_uri": f"{b}/discovery/v2.0/keys"}


def okta_oidc_discovery() -> dict:
    b = "https://plant-example.okta.com"
    return {"issuer": b, "authorization_endpoint": f"{b}/oauth2/v1/authorize", "token_endpoint": f"{b}/oauth2/v1/token",
            "jwks_uri": f"{b}/oauth2/v1/keys"}


class MockEnterpriseIdp(FakeIdentityProvider):
    """Signs people in over SAML or OIDC the way Supabase reports it: amr ``sso/saml`` / ``sso/oidc``, provider
    ``sso:<provider id>``."""

    sso_id: str = "00000000-0000-0000-0000-0000000000aa"

    def sign_in_saml(self, email: str) -> str:
        return self._token(email, "sso/saml", f"sso:{self.sso_id}")

    def sign_in_oidc(self, email: str) -> str:
        return self._token(email, "sso/oidc", f"sso:{self.sso_id}")
