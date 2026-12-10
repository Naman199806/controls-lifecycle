"""E2E (brief 146): prove a CMMS connection with `python scripts/cmms_check.py --vendor ...`.

A pilot admin puts a trial key in their own environment variable and runs the script: it reads with GET
(MaintainX) or FindRequest (Fiix) only, prints counts and the first record's field names, never a value
and never the key, and says whether our mapping covers what it needs. Here the vendor is a replay of
synthetic recordings (no network); the real run is the same code with the real HTTPS transport.
"""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from parser.cmms import check_read_only
from parser.cmms.testing import RecordedTransport

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "packages" / "parser" / "tests" / "cmms" / "fixtures"
MX_KEY = "trial-maintainx-key-AbC123xyz"
FX_KEY = "appKeyTrial1:accessKeyTrial2:secretKeyTrial3"
VALUES = ("Case packer", "BP-1", "Bosch", "1769-PA4", "Packaging hall", "Keyence", "WO#00412")


def _script():
    spec = importlib.util.spec_from_file_location("cmms_check", ROOT / "scripts" / "cmms_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(argv, environ, transport):
    out = io.StringIO()
    code = _script().main(argv, environ=environ, transport=transport, out=out)
    return code, out.getvalue()


def test_maintainx_trial_key_is_proven_without_leaking_anything():
    t = RecordedTransport(FIX / "maintainx_recorded.json")
    code, text = _run(["--vendor", "maintainx"], {"CMMS_CHECK_MAINTAINX_KEY": MX_KEY}, t)
    assert code == 0, text
    assert "assets: 4" in text and "work_orders: 4" in text and "locations: 2" in text
    assert "fields in the first record:" in text and "manufacturer" in text and "extraFields" in text
    assert "RESULT: connection works; mapping covers every needed field" in text
    assert MX_KEY not in text and all(v not in text for v in VALUES)
    for r in t.sent:                                         # read-only: GET only, nothing with a body
        check_read_only(r)
    assert {r.method for r in t.sent} == {"GET"} and all(r.json is None for r in t.sent)


def test_fiix_trial_keys_are_proven_and_only_find_requests_are_sent():
    t = RecordedTransport(FIX / "fiix_recorded.json")
    code, text = _run(["--vendor", "fiix", "--base-url", "https://acme.macmms.com", "--json"],
                      {"CMMS_CHECK_FIIX_KEY": FX_KEY}, t)
    assert code == 0, text
    report = json.loads(text)
    assert report["ok"] and report["mapping_ok"] and report["kind"] == "fiix"
    assert {r["resource"]: r["count"] for r in report["resources"]}["assets"] == 3
    for piece in FX_KEY.split(":"):
        assert piece not in text
    assert {(r.method, r.json["_maCn"]) for r in t.sent} == {("POST", "FindRequest")}


def test_wrong_key_says_what_to_do():
    t = RecordedTransport(FIX / "maintainx_recorded.json", fail=[401])
    code, text = _run(["--vendor", "maintainx"], {"CMMS_CHECK_MAINTAINX_KEY": MX_KEY}, t)
    assert code == 2 and "FAILED: wrong_key (HTTP 401)" in text and "API Keys" in text and MX_KEY not in text


def test_key_only_from_the_environment():
    code, text = _run(["--vendor", "maintainx"], {}, None)
    assert code == 3 and "CMMS_CHECK_MAINTAINX_KEY" in text
    code, text = _run(["--vendor", "fiix"], {"CMMS_CHECK_FIIX_KEY": FX_KEY}, None)   # no address: nothing sent
    assert code == 2 and "wrong_address" in text and "secretKeyTrial3" not in text
    with pytest.raises(SystemExit):
        _run(["--vendor", "maintainx", "--api-key", MX_KEY], {}, None)              # no such option


def test_script_runs_as_a_command():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "cmms_check.py"), "--help"], capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0 and "--vendor" in r.stdout and "never values" in r.stdout


def test_web_shows_the_same_failure_messages_as_the_api():
    """Offline (mock) and live setup screens say the same thing for each failure reason."""
    from parser.cmms import MESSAGES

    ts = (ROOT / "apps" / "web" / "features" / "integrations" / "logic.ts").read_text(encoding="utf-8")
    ts = ts.replace('\\"', '"')
    for reason, by_vendor in MESSAGES.items():
        assert f"{reason}:" in ts, reason
        for vendor, message in by_vendor.items():
            assert message in ts, f"{reason}/{vendor} differs between parser.cmms.check and features/integrations/logic.ts"
