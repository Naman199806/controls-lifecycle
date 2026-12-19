import pytest
from api.core.sso_metadata import (MetadataError, oidc_discovery_url, parse_oidc_discovery, parse_saml_metadata,
                                   service_provider_details)

from mock_idp import (ENTRA_TENANT, FAKE_CERT_SHA256, entra_oidc_discovery, entra_saml_metadata,
                      okta_oidc_discovery, okta_saml_metadata)


def test_entra_saml_metadata():
    idp = parse_saml_metadata(entra_saml_metadata())
    assert idp.vendor == "entra" and idp.entity_id.endswith(f"{ENTRA_TENANT}/")
    assert idp.sso_binding.endswith("HTTP-Redirect") and idp.sso_url.startswith("https://login.microsoftonline.com/")
    assert idp.cert_sha256 == (FAKE_CERT_SHA256,)


def test_okta_saml_metadata():
    idp = parse_saml_metadata(okta_saml_metadata().encode())
    assert idp.vendor == "okta" and idp.logout_url and idp.sso_url.startswith("https://plant-example.okta.com/")


@pytest.mark.parametrize("bad, why", [
    ("<x", "valid, safe XML"),
    ('<!DOCTYPE a [<!ENTITY e "x">]><a>&e;</a>', "valid, safe XML"),
    ('<EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata" entityID="a"/>', "IDPSSODescriptor"),
    (entra_saml_metadata().replace("https://login.microsoftonline", "http://login.microsoftonline"), "https"),
    (entra_saml_metadata(cert="!!notbase64"), "base64"),
    (entra_saml_metadata().replace("<X509Certificate>", "<Nope>").replace("</X509Certificate>", "</Nope>"),
     "no signing certificate"),
])
def test_bad_saml_metadata_is_refused(bad, why):
    with pytest.raises(MetadataError, match=why):
        parse_saml_metadata(bad)


def test_oversized_metadata_refused():
    with pytest.raises(MetadataError, match="too large"):
        parse_saml_metadata(b"<a>" + b"x" * 600_000 + b"</a>")


def test_oidc_discovery_entra_and_okta():
    assert parse_oidc_discovery(entra_oidc_discovery()).vendor == "entra"
    assert parse_oidc_discovery(okta_oidc_discovery()).vendor == "okta"


def test_oidc_endpoint_on_other_host_refused():
    doc = okta_oidc_discovery() | {"token_endpoint": "https://evil.example/token"}
    with pytest.raises(MetadataError, match="different host"):
        parse_oidc_discovery(doc)
    with pytest.raises(MetadataError, match="https"):
        parse_oidc_discovery(okta_oidc_discovery() | {"jwks_uri": "http://plant-example.okta.com/keys"})
    with pytest.raises(MetadataError):
        parse_oidc_discovery([])


def test_discovery_urls_and_sp_details():
    assert oidc_discovery_url("entra", ENTRA_TENANT).startswith("https://login.microsoftonline.com/1111")
    assert oidc_discovery_url("okta", "Plant-Example.okta.com") == \
        "https://plant-example.okta.com/.well-known/openid-configuration"
    for v, x in (("entra", "not-a-guid"), ("okta", "evil.example.com"), ("ping", "x")):
        with pytest.raises(MetadataError):
            oidc_discovery_url(v, x)
    sp = service_provider_details("https://proj.supabase.example/", "abc")
    assert sp["acs_url"] == "https://proj.supabase.example/auth/v1/sso/saml/acs"
