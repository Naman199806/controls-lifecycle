"""Finding: UrllibFetcher fetched any https URL, including private and cloud-metadata IPs.

No network: the opener is replaced with a recorder, and DNS is stubbed.
"""
from __future__ import annotations

import socket
import urllib.request

import pytest

from worker.deps import UrllibFetcher


class _Reached(Exception):
    pass


@pytest.fixture()
def no_network(monkeypatch):
    calls: list[str] = []

    def record(*args, **kwargs):
        req = args[1] if len(args) > 1 and not isinstance(args[0], (str, urllib.request.Request)) else args[0]
        calls.append(getattr(req, "full_url", req))
        raise _Reached()

    monkeypatch.setattr(urllib.request, "urlopen", record)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", record)
    return calls


@pytest.mark.parametrize("url", [
    "https://169.254.169.254/latest/meta-data/",   # AWS/GCP/Azure metadata
    "https://127.0.0.1/",
    "https://10.0.0.5/admin",
    "https://192.168.1.10/",
    "https://[::1]/",
    "https://[::ffff:169.254.169.254]/",
    "https://100.64.0.1/",                          # carrier-grade NAT
])
def test_private_and_metadata_ips_are_refused(no_network, url):
    with pytest.raises(ValueError):
        UrllibFetcher().fetch(url)
    assert no_network == []


def test_hostname_resolving_to_private_ip_is_refused(no_network, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", 443))])
    with pytest.raises(ValueError):
        UrllibFetcher().fetch("https://intranet.example.com/")
    assert no_network == []


def test_redirect_to_private_ip_is_refused():
    from worker.deps import _SafeRedirect
    req = urllib.request.Request("https://vendor.example.com/a")
    with pytest.raises(ValueError):
        _SafeRedirect().redirect_request(req, None, 302, "Found", {}, "https://169.254.169.254/")


def test_public_host_still_fetched(no_network, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))])
    with pytest.raises(_Reached):
        UrllibFetcher().fetch("https://vendor.example.com/pcn.pdf")
    assert no_network == ["https://vendor.example.com/pcn.pdf"]


def test_http_still_refused(no_network):
    with pytest.raises(ValueError):
        UrllibFetcher().fetch("http://vendor.example.com/")
