"""Pure helpers of store.tenant_admin (no database)."""
from __future__ import annotations

import csv
import io

import pytest

from store import tenant_admin as ta
from store.errors import StoreInvalidInput


@pytest.mark.parametrize("raw, want", [
    ("Plant.Example.com", "plant.example.com"),
    ("@acme-foods.co.uk", "acme-foods.co.uk"),
    (" example.org. ", "example.org"),
])
def test_normalize_domain(raw, want):
    assert ta.normalize_domain(raw) == want


@pytest.mark.parametrize("bad", ["", "localhost", "exa mple.com", "-bad.com", "x" * 300 + ".com", "gmail.com",
                                 "Outlook.com", "a..b.com", "http://example.com"])
def test_normalize_domain_rejects(bad):
    with pytest.raises(StoreInvalidInput):
        ta.normalize_domain(bad)


def test_email_domain():
    assert ta.email_domain("Jo.Smith@Plant.Example.com") == "plant.example.com"
    assert ta.email_domain("someone@gmail.com") is None        # public mail is never an SSO domain
    assert ta.email_domain("not-an-email") is None
    assert ta.email_domain("@example.com") is None


def test_providers_are_supabase_ids_with_full_names():
    assert ta.PROVIDERS == {"azure": "Microsoft Entra ID", "google": "Google Workspace",
                            "saml": "SAML 2.0 (Entra ID, Okta, other)", "oidc": "OpenID Connect (Okta, other)"}


def test_table_csv_is_formula_safe_and_keeps_every_column():
    out = ta.table_csv([{"id": 1, "name": "=HYPERLINK(\"x\")"}, {"id": 2, "extra": {"a": 1}, "name": None}])
    got = list(csv.reader(io.StringIO(out)))
    assert got[0] == ["id", "name", "extra"]
    assert got[1] == ["1", "'=HYPERLINK(\"x\")", ""]
    assert got[2] == ["2", "", '{"a": 1}']
    assert ta.table_csv([]) == "\n"


def test_export_storage_ref():
    assert ta.export_storage_ref("e1") == "exports/e1.zip"
