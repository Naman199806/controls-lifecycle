"""Behind a proxy or firewall that inspects TLS (brief 337): every client the installed program uses to reach our API
trusts the computer's certificate store, where IT installs such a root, as well as the public ones.

The store is stood in for by ``SSLContext.load_default_certs``; the handshake is real, on 127.0.0.1, with certificates made
for this run."""
from __future__ import annotations

import ssl
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging" / "rig"))

import net  # noqa: E402
from collector import service, updater  # noqa: E402
from collector.client import ApiClient  # noqa: E402
from collector.config import Config  # noqa: E402
from collector.fleet_start import api_client  # noqa: E402


@pytest.fixture()
def firewall(tmp_path, monkeypatch):
    """An HTTPS server whose root only the "Windows store" knows."""
    ca = net.Authority("Sample firewall CA", tmp_path)
    cloud = net.Cloud()
    port = cloud.https_hello(ca.leaf("localhost"))

    def windows_store(self, purpose=ssl.Purpose.SERVER_AUTH):
        self.load_verify_locations(str(ca.cert_file))

    monkeypatch.setattr(ssl.SSLContext, "load_default_certs", windows_store)
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    yield f"https://localhost:{port}"
    cloud.close()


def _clients(url: str):
    cfg = Config(api_url=url, api_key_env="X", folders=[])
    yield "uploads", ApiClient(url, "sample").http
    yield "doctor", service.api_http(cfg, "sample")
    yield "fleet and live connections", api_client(cfg, "sample")
    yield "updater", updater.WindowsHost(api_url=url, api_key="sample").client


def test_every_client_of_the_installed_program_trusts_the_computers_store(firewall):
    for name, client in _clients(firewall):
        with client:
            assert client.get(f"{firewall}/health").status_code == 200, name


def test_an_unknown_root_is_still_refused(tmp_path):
    ca = net.Authority("Sample stranger CA", tmp_path)
    cloud = net.Cloud()
    url = f"https://localhost:{cloud.https_hello(ca.leaf('localhost'))}"
    try:
        for name, client in _clients(url):
            with client, pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
                client.get(f"{url}/health")
    finally:
        cloud.close()


def test_doctor_says_to_install_the_root_when_the_certificate_is_refused():
    def refused(request):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer", request=request)

    with httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(refused)) as http:
        findings = service.check_scopes(http)
    for f in findings:
        assert not f.check.ok
        assert "Trusted Root" in f.fix and "restart the service" in f.fix


def test_with_no_internet_the_upload_and_update_messages_say_what_to_do(tmp_path):
    def down(request):
        raise httpx.ConnectError("no route", request=request)

    client = ApiClient("https://api.example.test", "sample", transport=httpx.MockTransport(down))
    for call in (lambda: client.job_status("x"), lambda: client.upload(Path(__file__), "0" * 64)):
        with pytest.raises(Exception, match="collector doctor"):
            call()
    client.close()

    (tmp_path / "collector.toml").write_text('api_url = "https://api.example.test"\n', encoding="utf-8")
    host = updater.WindowsHost(transport=httpx.MockTransport(down))
    res = updater.run_update(tmp_path / "program", tmp_path, host, check_only=True)
    assert res.status == "failed" and "collector doctor" in res.detail


def test_the_commands_that_make_their_own_client_trust_it_too(firewall, monkeypatch, tmp_path):
    from collector.mapping import __main__ as mapping_cli
    from collector.mqtt.upload import HttpLiveUploader
    from collector.sources.historian import __main__ as historian_cli

    monkeypatch.setenv("COLLECTOR_API_KEY", "sample")
    cfg = Config(api_url=firewall, api_key_env="COLLECTOR_API_KEY", folders=[])
    for name, client in (("mapping", mapping_cli._http(cfg)),
                         ("historian", historian_cli._http({"api_url": firewall})),
                         ("mqtt", HttpLiveUploader(firewall, "sample").http)):
        with client:
            assert client.get("/health").status_code == 200, name
