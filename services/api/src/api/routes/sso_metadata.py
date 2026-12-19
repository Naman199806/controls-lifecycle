"""Check an identity provider's metadata before saving it (brief 276). Owner/admin only; nothing is stored here.

GET  /settings/security/sso/service-provider      what to enter in Entra ID / Okta (entity id, ACS URL, attributes)
POST /settings/security/sso/metadata/preview      parse pasted SAML XML or an OIDC discovery document and show what we
                                                  understood (endpoints, vendor, signing-certificate fingerprints)
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..core import sso as sso_core
from ..core import sso_metadata as md
from ..deps import require

router = APIRouter(tags=["sso"])


class PreviewIn(BaseModel):
    kind: Literal["saml", "oidc"]
    saml_xml: Optional[str] = Field(default=None, max_length=md.MAX_METADATA_BYTES)
    oidc: Optional[dict[str, Any]] = None


class PreviewOut(BaseModel):
    kind: Literal["saml", "oidc"]
    vendor: Literal["entra", "okta", "other"]
    issuer: str
    sign_in_url: str
    sign_out_url: Optional[str] = None
    cert_sha256: list[str] = []
    note: str


@router.get("/settings/security/sso/service-provider")
def service_provider(principal=Depends(require("plant:write"))) -> dict:
    base = sso_core.supabase_url_from_env()
    if not base:
        raise HTTPException(503, "SUPABASE_URL is not set on the API")
    return md.service_provider_details(base, "<assigned when you save>")


@router.post("/settings/security/sso/metadata/preview", response_model=PreviewOut)
def preview(body: PreviewIn, principal=Depends(require("plant:write"))) -> PreviewOut:
    try:
        if body.kind == "saml":
            if not body.saml_xml:
                raise HTTPException(422, "Paste the SAML metadata XML")
            i = md.parse_saml_metadata(body.saml_xml)
            return PreviewOut(kind="saml", vendor=i.vendor, issuer=i.entity_id, sign_in_url=i.sso_url,
                              sign_out_url=i.logout_url, cert_sha256=list(i.cert_sha256),
                              note="Compare the certificate fingerprint with your identity provider's console.")
        if body.oidc is None:
            raise HTTPException(422, "Paste the OpenID configuration (.well-known/openid-configuration)")
        o = md.parse_oidc_discovery(body.oidc)
        return PreviewOut(kind="oidc", vendor=o.vendor, issuer=o.issuer, sign_in_url=o.authorization_endpoint,
                          note="Keys are fetched by Supabase Auth from the key set URL in this document.")
    except md.MetadataError as e:
        raise HTTPException(422, str(e)) from None


__all__ = ["router"]
