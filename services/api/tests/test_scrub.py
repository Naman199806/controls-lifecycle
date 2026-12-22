"""Brief 279: no personal data or secret survives scrubbing. All values here are synthetic."""
from __future__ import annotations

import pytest

from api.core.scrub import REDACTED, scrub_path, scrub_text, scrub_value

JWT = ".".join(["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiJ4In0", "c2lnbmF0dXJlLXRleHQ"])   # built from parts
KEY = "-".join(["sk", "live", "AbCdEf0123456789xyz"])
SECRETS = [
    ("login failed for sam.ortiz@example.test", "sam.ortiz@example.test"),
    ("Authorization: Bearer abcdefghijklmnop12345", "abcdefghijklmnop12345"),
    (f"token {JWT} rejected", JWT),
    ("could not connect postgresql://svc_user:Hunter2pass@db.internal:5432/app", "Hunter2pass"),
    ("could not connect postgresql://svc_user:Hunter2pass@db.internal:5432/app", "svc_user"),
    ("GET /x?api_key=SECRET-VALUE-1234&page=2 failed", "SECRET-VALUE-1234"),
    ("password=hunter2 given", "hunter2"),
    ("SENTRY_DSN: https-thing-abc123 set", "https-thing-abc123"),
    ("OPC server at 10.20.30.40 timed out", "10.20.30.40"),
    ("call +1 555 123 4567 or (555) 123-4567", "555 123 4567"),
    ("open C:\\Users\\sam.ortiz\\Desktop\\export.csv", "sam.ortiz"),
    ("open /home/sam.ortiz/export.csv", "sam.ortiz"),
    ("blob 0123456789abcdef0123456789abcdef0123 end", "0123456789abcdef0123456789abcdef0123"),
    (f"key {KEY} used", KEY),
]


@pytest.mark.parametrize("text,leak", SECRETS)
def test_secret_is_gone(text, leak):
    assert leak not in scrub_text(text)


def test_request_id_survives():
    rid = "0198f2a4-7c3e-7b1a-8f00-1234567890ab"
    assert rid in scrub_text(f"failed request {rid}")


def test_url_query_string_dropped():
    out = scrub_text("fetch https://app.example.test/lines/1?token=abc&u=sam failed")
    assert "token" not in out and "sam" not in out and "https://app.example.test/lines/1" in out


def test_text_is_cut():
    assert len(scrub_text("x " * 2000)) <= 501


def test_none_and_non_strings():
    assert scrub_text(None) == "" and scrub_text(42) == "42"


def test_values_by_key_and_nesting():
    out = scrub_value({"Authorization": "Bearer zzz", "user_email": "a@b.test", "phone": "555", "ok": "fine",
                       "nested": {"password": "p", "list": [{"api_key": "k"}, "mail a@b.test"]}, "n": 3})
    assert out["Authorization"] == REDACTED and out["user_email"] == REDACTED and out["phone"] == REDACTED
    assert out["ok"] == "fine" and out["n"] == 3
    assert out["nested"]["password"] == REDACTED and out["nested"]["list"][0]["api_key"] == REDACTED
    assert "a@b.test" not in str(out)


def test_value_depth_and_size_bounded():
    deep: dict = {}
    cur = deep
    for _ in range(20):
        cur["x"] = {}
        cur = cur["x"]
    assert REDACTED in str(scrub_value(deep))
    assert len(scrub_value({str(i): i for i in range(500)})) <= 30


def test_path_drops_query_and_fragment():
    assert scrub_path("/lines/abc?token=1#frag") == "/lines/abc"


def test_data_file_names_are_not_kept():
    out = scrub_text("failed reading Line3_Packaging stops (final).xlsx and C:\\Users\\sam\\Desktop\\export.CSV")
    assert "Line3" not in out and "export" not in out and "xlsx" not in out.lower().replace("[file]", "")
