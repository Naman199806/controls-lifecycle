"""The collector on the plant PC, attacked (brief 370, item 6): a false server, a changed update package, a
configuration that points elsewhere. It must refuse, and it must never write toward the plant. No database; runs
everywhere the collector is installed. SAMPLE keys and certificates are made for the run."""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

pytest.importorskip("collector")

from collector import signing, updater  # noqa: E402
from collector.client import ApiClient  # noqa: E402
from collector.config import parse_config  # noqa: E402
from collector.errors import CollectorConfigError, CollectorUploadError  # noqa: E402
from collector.updates.remote_config import apply_config, load_settings  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
API = "https://api.sample.invalid"
KEY = "-".join(["sample", "collector", "key"])


def _server(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


class _Recorder(BaseHTTPRequestHandler):
    seen: list[str | None] = []
    target = ""

    def do_GET(self):  # noqa: N802 - the base class names it
        type(self).seen.append(self.headers.get("X-API-Key"))
        if self.target:
            self.send_response(302)
            self.send_header("Location", self.target + self.path)
        else:
            self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *args):
        pass


def test_a_false_server_with_its_own_certificate_never_sees_the_key(tmp_path, monkeypatch):
    sys.path.insert(0, str(REPO / "services" / "collector" / "packaging" / "rig"))
    import net

    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    cloud = net.Cloud()
    try:
        url = f"https://localhost:{cloud.https_hello(net.Authority('Sample false CA', tmp_path).leaf('localhost'))}"
        client = ApiClient(url, KEY)
        with pytest.raises(CollectorUploadError, match="ConnectError"):
            client.job_status("00000000-0000-0000-0000-000000000000")
        client.close()
    finally:
        cloud.close()


def test_a_server_that_redirects_does_not_get_the_key_passed_on():
    there = type("There", (_Recorder,), {"seen": [], "target": ""})
    second, second_url = _server(there)
    here = type("Here", (_Recorder,), {"seen": [], "target": second_url})
    first, first_url = _server(here)
    try:
        client = ApiClient(first_url, KEY)
        with pytest.raises(CollectorUploadError):
            client.job_status("00000000-0000-0000-0000-000000000000")
        client.close()
        assert here.seen == [KEY] and there.seen == []
    finally:
        first.shutdown()
        second.shutdown()


def test_the_updater_sends_the_key_to_its_own_api_only():
    seen = {}

    def answer(request: httpx.Request) -> httpx.Response:
        seen[request.url.host] = request.headers.get("x-api-key")
        return httpx.Response(200, json={})

    host = updater.WindowsHost(api_url=API, api_key=KEY, transport=httpx.MockTransport(answer))
    host.get_json(f"{API}/collector/releases/latest")
    host.get_json("https://elsewhere.sample.invalid/offer.json")
    assert seen == {"api.sample.invalid": KEY, "elsewhere.sample.invalid": None}


def _offer(pem: bytes, url: str = f"{API}/dl/collector.exe", **change) -> dict:
    body = b"SAMPLE-EXE 9.9.9"
    text = json.dumps({"version": "9.9.9", "url": url, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)})
    offer = {"manifest": text, "signature": signing.sign_manifest(pem, text)}
    offer.update(change)
    return offer


def test_a_changed_update_package_is_refused():
    ours, trusted = signing.generate_key()
    theirs, _ = signing.generate_key()
    assert signing.verify_offer(_offer(ours), [trusted], API).release.version == "9.9.9"
    good = _offer(ours)
    for bad in (_offer(theirs),
                {**good, "manifest": good["manifest"].replace("9.9.9", "9.9.8")},
                {**good, "signature": base64.b64encode(b"\0" * 64).decode()},
                {"manifest": good["manifest"]},
                _offer(ours, url="https://elsewhere.sample.invalid/collector.exe"),
                _offer(ours, url="http://api.sample.invalid/dl/collector.exe")):
        with pytest.raises(signing.ReleaseError):
            signing.verify_offer(bad, [trusted], API)


@pytest.mark.parametrize("document", [
    {"api_url": "https://elsewhere.sample.invalid"}, {"proxy": "http://elsewhere.sample.invalid:8080"},
    {"write": [{"address": "N7:0", "value": 1}]}, {"read": {"api_url": "https://elsewhere.sample.invalid"}},
    {"signals": {"../../outside": []}}, {"signals": {"c1": [{"address": "a", "value": 1}]}},
    {"signals": {"c1": [{"address": "a", "params": {"setpoint": 1}}]}}])
def test_a_cloud_config_that_points_elsewhere_or_writes_is_refused(tmp_path, document):
    with pytest.raises(CollectorConfigError):
        apply_config(tmp_path, 2, document)
    assert load_settings(tmp_path) == {} and not list(tmp_path.rglob("*.toml"))


def test_an_address_without_https_is_refused():
    with pytest.raises(CollectorConfigError, match="https"):
        parse_config({"api_url": "http://api.sample.invalid", "api_key_env": "X", "folders": []})


#: Calls that change a value in a PLC, an OPC UA server or a drive, by the names the client libraries use.
WRITE_CALLS = {"write", "write_value", "write_values", "set_value", "set_values", "set_writable", "call_method",
               "write_tag", "write_var", "write_area", "write_db", "db_write", "mb_write", "ab_write", "eb_write",
               "write_coil", "write_coils", "write_register", "write_registers", "plc_stop", "plc_hot_start",
               "plc_cold_start", "set_attribute_single", "set_plc_time", "remote_run", "remote_stop"}


def test_the_collector_has_no_call_that_writes_toward_the_plant():
    """``.write`` on a file is fine; anything else with these names in the code that reads the plant is not."""
    found = []
    source = REPO / "services" / "collector" / "src" / "collector"
    for path in source.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            name = node.func.attr
            if name not in WRITE_CALLS:
                continue
            on = ast.unparse(node.func.value)
            if name == "write" and not any(w in on.lower() for w in ("plc", "driver", "node", "tag")):
                continue
            found.append(f"{path.relative_to(source)}:{node.lineno} {on}.{name}")
    assert found == []
