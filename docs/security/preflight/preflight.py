#!/usr/bin/env python3
"""Racklore pre-flight: will this collector host be able to reach the service, and the OPC UA server?

Run it on the collector host (Windows or Linux) before install, and attach the printed report to your change
ticket. Python 3.9+, standard library only (an OPC UA certificate check uses `cryptography` and `asyncua` when
they are installed, which they are on a collector host with the OPC UA extra).

    python preflight.py --api https://api.example.com [--opcua opc.tcp://10.1.2.3:4840] [--trusted-certs DIR]
                        [--expect-issuer "Your Corporate CA"] [--json]

What it does, and nothing else:
  1. resolves the API host and opens a TCP connection to port 443            (outbound reach)
  2. completes a TLS handshake and reports who issued the certificate        (TLS inspection)
  3. requests GET /health over HTTPS                                         (proxy and firewall pass-through)
  4. lists the proxy settings this host would use                            (proxy settings)
  5. with --opcua: sends one OPC UA Hello to the endpoint and reads the Acknowledge; with asyncua installed, also
     lists the server's certificates and checks validity dates and, with --trusted-certs, trust     (OPC UA reach)

What it never does: it sends no plant data, no tag value, no file, no credential, and it opens no session on the
OPC UA server (a Hello is the protocol's first handshake message; it reads nothing and writes nothing). The only
hosts it contacts are the ones you pass on the command line. It writes no file and sends no telemetry. The report
is printed to your screen; you decide where it goes. Exit code 0 = all pass, 1 = any fail, 2 = bad arguments.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import socket
import ssl
import struct
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

VERSION = "1.0.0"
TIMEOUT = 8.0
#: Issuer names of common TLS-inspecting (man-in-the-middle) gateways. A match is a WARN: the collector then
#: needs the gateway's CA in its trust store, or a bypass rule for the API host (docs/security/ot-network-fit.md).
INSPECTION_HINTS = ("zscaler", "palo alto", "fortinet", "fortigate", "forcepoint", "blue coat", "bluecoat",
                    "symantec web", "netskope", "cisco umbrella", "sophos", "mcafee web", "checkpoint", "websense",
                    "trellix", "squid", "mitmproxy", "untangle")

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"


class Result:
    def __init__(self, name: str, status: str, detail: str, fix: str = ""):
        self.name, self.status, self.detail, self.fix = name, status, detail, fix

    def as_dict(self) -> dict:
        return {"check": self.name, "status": self.status, "detail": self.detail, "fix": self.fix}


# ---- 1. reach ------------------------------------------------------------------------------------------

def check_reach(host: str, port: int = 443) -> Result:
    try:
        addrs = sorted({a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
    except OSError as e:
        return Result("Outbound reach", FAIL, f"cannot resolve {host}: {e}",
                      "Allow DNS for the host, or add it to the DNS allow-list.")
    last = ""
    for ip in addrs:
        try:
            with socket.create_connection((ip, port), timeout=TIMEOUT):
                return Result("Outbound reach", PASS, f"{host} resolves to {', '.join(addrs)}; TCP {port} open to {ip}")
        except OSError as e:
            last = f"{ip}: {e}"
    return Result("Outbound reach", FAIL, f"{host} resolves but TCP {port} is blocked ({last})",
                  f"Allow outbound TCP {port} from this host to {host} (see the firewall rules in "
                  "docs/security/ot-network-fit.md).")


# ---- 2. TLS inspection -----------------------------------------------------------------------------------

def _name(rdns) -> str:
    return ", ".join(f"{k}={v}" for rdn in rdns for k, v in rdn)


def check_tls(host: str, port: int = 443, expect_issuer: str = "") -> Result:
    ctx = ssl.create_default_context()
    verified, err = True, ""
    try:
        conn = socket.create_connection((host, port), timeout=TIMEOUT)
        tls = ctx.wrap_socket(conn, server_hostname=host)
    except ssl.SSLCertVerificationError as e:
        verified, err = False, e.verify_message or str(e)
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        try:
            tls = ctx.wrap_socket(socket.create_connection((host, port), timeout=TIMEOUT), server_hostname=host)
        except OSError as e2:
            return Result("TLS (inspection)", FAIL, f"handshake failed: {e2}", "")
    except OSError as e:
        return Result("TLS (inspection)", FAIL, f"handshake failed: {e}", "Fix outbound reach first.")
    with tls:
        der = tls.getpeercert(binary_form=True) or b""
        info = tls.getpeercert() or {}
        version = tls.version()
    fp = hashlib.sha256(der).hexdigest()[:16]
    issuer = _name(info.get("issuer", ())) if info else ""
    if not verified:
        return Result("TLS (inspection)", FAIL,
                      f"certificate not trusted by this host ({err}); presented by: {issuer or 'unknown issuer'}",
                      "A TLS-inspecting gateway is likely re-signing traffic. Install its CA on this host, or ask "
                      "IT to exempt the API host from inspection.")
    low = issuer.lower()
    hint = next((h for h in INSPECTION_HINTS if h in low), None)
    if expect_issuer and expect_issuer.lower() not in low:
        return Result("TLS (inspection)", WARN, f"{version}; issuer {issuer or '?'} is not '{expect_issuer}' "
                                                 f"(cert sha256 {fp}...)",
                      "If your gateway re-signs traffic this is expected; otherwise check for interception.")
    if hint:
        return Result("TLS (inspection)", WARN, f"{version}; issuer '{issuer}' looks like a TLS-inspecting gateway "
                                                 f"({hint}). Trusted by this host.",
                      "Fine if this host trusts the gateway CA. Exempting the API host from inspection is simpler.")
    return Result("TLS (inspection)", PASS, f"{version}; issuer {issuer or '?'} (cert sha256 {fp}...); no sign of "
                                            "inspection")


# ---- 3. HTTPS through the proxy ---------------------------------------------------------------------------

def check_https(api: str) -> Result:
    url = api.rstrip("/") + "/health"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"racklore-preflight/{VERSION}"}),
                                    timeout=TIMEOUT) as r:
            return Result("HTTPS request", PASS if 200 <= r.status < 300 else WARN, f"GET {url} -> HTTP {r.status}")
    except urllib.error.HTTPError as e:
        return Result("HTTPS request", FAIL, f"GET {url} -> HTTP {e.code}",
                      "403 or 407 usually means the proxy needs authentication or blocks the host.")
    except (urllib.error.URLError, OSError) as e:
        return Result("HTTPS request", FAIL, f"GET {url} failed: {getattr(e, 'reason', e)}",
                      "Check the proxy settings below, then the firewall rule.")


# ---- 4. proxy settings -------------------------------------------------------------------------------------

def check_proxy(api_host: str) -> Result:
    found = {k: v for k, v in urllib.request.getproxies().items()}
    env_no = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    bypass = bool(urllib.request.proxy_bypass(api_host))
    if not found:
        return Result("Proxy settings", PASS, "no proxy configured for this host (direct connection)")
    shown = "; ".join(f"{k}={_mask(v)}" for k, v in sorted(found.items()))
    note = " The API host bypasses the proxy." if bypass else ""
    return Result("Proxy settings", WARN, f"{shown}; NO_PROXY='{env_no}'.{note}",
                  "The collector uses this proxy for its HTTPS uploads. Set it in the collector config "
                  "(docs/collector.md) and allow the API host through it.")


def _mask(url: str) -> str:
    p = urlparse(url)
    return url if "@" not in p.netloc else url.replace(p.netloc, "***@" + p.netloc.rpartition("@")[2])


# ---- 5. OPC UA --------------------------------------------------------------------------------------------

def opcua_hello(host: str, port: int, endpoint: str) -> bytes:
    """One OPC UA TCP Hello message (Part 6, 7.1.2): the handshake that precedes any session."""
    url = endpoint.encode()
    body = struct.pack("<IIIII", 0, 65536, 65536, 0, 0) + struct.pack("<i", len(url)) + url
    return b"HELF" + struct.pack("<I", 8 + len(body)) + body


def check_opcua_reach(endpoint: str) -> Result:
    u = urlparse(endpoint)
    if u.scheme != "opc.tcp" or not u.hostname:
        return Result("OPC UA endpoint", FAIL, f"'{endpoint}' is not an opc.tcp:// URL", "")
    port = u.port or 4840
    try:
        with socket.create_connection((u.hostname, port), timeout=TIMEOUT) as s:
            s.settimeout(TIMEOUT)
            s.sendall(opcua_hello(u.hostname, port, endpoint))
            head = s.recv(8)
    except OSError as e:
        return Result("OPC UA endpoint", FAIL, f"{u.hostname}:{port} did not answer ({e})",
                      "Allow TCP to the OPC UA port from the collector host (inside the plant network).")
    if head[:3] == b"ACK":
        return Result("OPC UA endpoint", PASS, f"{u.hostname}:{port} answered the OPC UA Hello with Acknowledge")
    if head[:3] == b"ERR":
        return Result("OPC UA endpoint", WARN, f"{u.hostname}:{port} is OPC UA but refused the Hello",
                      "Check the endpoint URL path and the server's connection limit.")
    return Result("OPC UA endpoint", FAIL, f"{u.hostname}:{port} answered, but not with OPC UA ({head[:8]!r})",
                  "Wrong port, or something else is listening there.")


def _cert_summary(der: bytes, trusted_dir: str, today: dt.datetime) -> tuple[str, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    c = x509.load_der_x509_certificate(der)
    fp = c.fingerprint(hashes.SHA256()).hex()
    nb, na = c.not_valid_before_utc, c.not_valid_after_utc
    cn = c.subject.rfc4514_string()
    if today < nb:
        return FAIL, f"{cn}: not valid until {nb:%Y-%m-%d}"
    if today > na:
        return FAIL, f"{cn}: expired {na:%Y-%m-%d}"
    left = (na - today).days
    trust = ""
    if trusted_dir:
        known = set()
        for name in os.listdir(trusted_dir):
            p = os.path.join(trusted_dir, name)
            try:
                raw = open(p, "rb").read()
                tc = x509.load_der_x509_certificate(raw) if raw[:1] == b"\x30" else x509.load_pem_x509_certificate(raw)
                known.add(tc.fingerprint(hashes.SHA256()).hex())
            except (ValueError, OSError):
                continue
        if fp not in known:
            return WARN, f"{cn}: valid for {left} days but NOT in the trust list {trusted_dir} (sha256 {fp[:16]}...)"
        trust = ", trusted"
    return (WARN if left < 30 else PASS), f"{cn}: valid for {left} more days{trust} (sha256 {fp[:16]}...)"


def check_opcua_certs(endpoint: str, trusted_dir: str, today: dt.datetime | None = None) -> Result:
    today = today or dt.datetime.now(dt.timezone.utc)
    try:
        import asyncio

        from asyncua import Client
    except ImportError:
        return Result("OPC UA certificate", SKIP, "asyncua is not installed here, so the server certificate was not "
                      "read", "Run this on the collector host (OPC UA extra installed), or pass a certificate file "
                      "to your OT team for review.")
    try:
        async def get():
            c = Client(endpoint, timeout=TIMEOUT)
            return await c.connect_and_get_server_endpoints()
        eps = asyncio.run(get())
    except Exception as e:  # noqa: BLE001 - any failure is a finding, not a crash
        return Result("OPC UA certificate", FAIL, f"could not list the server's endpoints: {type(e).__name__}: {e}", "")
    certs = {bytes(e.ServerCertificate) for e in eps if getattr(e, "ServerCertificate", None)}
    if not certs:
        return Result("OPC UA certificate", WARN, f"{len(eps)} endpoint(s), none with a certificate (security None "
                      "only)", "Ask OT to enable Sign or SignAndEncrypt; the collector refuses unsecured writes anyway "
                      "(it never writes).")
    worst, lines = PASS, []
    for der in certs:
        try:
            st, line = _cert_summary(der, trusted_dir, today)
        except Exception as e:  # noqa: BLE001
            st, line = FAIL, f"unreadable certificate ({type(e).__name__})"
        lines.append(line)
        worst = FAIL if FAIL in (worst, st) else WARN if WARN in (worst, st) else PASS
    return Result("OPC UA certificate", worst, " | ".join(lines),
                  "" if worst == PASS else "Renew the certificate, or add it to the collector's trust list.")


# ---- report --------------------------------------------------------------------------------------------------

def run(api: str, opcua: str = "", trusted_dir: str = "", expect_issuer: str = "") -> list[Result]:
    u = urlparse(api)
    if u.scheme != "https" or not u.hostname:
        raise ValueError("--api must be an https:// URL")
    host, port = u.hostname, u.port or 443
    out = [check_reach(host, port)]
    if out[0].status == PASS:
        out += [check_tls(host, port, expect_issuer), check_https(api)]
    else:
        out += [Result("TLS (inspection)", SKIP, "needs outbound reach"), Result("HTTPS request", SKIP, "needs outbound reach")]
    out.append(check_proxy(host))
    if opcua:
        out.append(check_opcua_reach(opcua))
        out.append(check_opcua_certs(opcua, trusted_dir) if out[-1].status in (PASS, WARN) else
                   Result("OPC UA certificate", SKIP, "needs the endpoint to answer"))
    return out


def render(results: list[Result], api: str, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    bad = sum(r.status == FAIL for r in results)
    lines = ["Racklore pre-flight report", f"  time      {now:%Y-%m-%d %H:%M:%S} UTC",
             f"  host      {platform.node()} ({platform.system()} {platform.release()}), Python {platform.python_version()}",
             f"  tool      preflight.py {VERSION}", f"  checked   {api}", "  sent      nothing but the checks below", ""]
    for r in results:
        lines.append(f"[{r.status:<4}] {r.name}: {r.detail}")
        if r.fix and r.status in (FAIL, WARN):
            lines.append(f"         -> {r.fix}")
    lines += ["", f"RESULT: {'FAIL' if bad else 'PASS'} ({bad} failed, {sum(r.status == WARN for r in results)} warnings)"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Racklore collector pre-flight (read-only; sends no plant data).")
    ap.add_argument("--api", required=True, help="the Racklore API address, e.g. https://api.example.com")
    ap.add_argument("--opcua", default="", help="an OPC UA endpoint to test, e.g. opc.tcp://10.1.2.3:4840")
    ap.add_argument("--trusted-certs", default="", help="folder of trusted OPC UA certificates (DER or PEM)")
    ap.add_argument("--expect-issuer", default="", help="issuer name you expect on the API certificate (e.g. your gateway)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    a = ap.parse_args(argv)
    try:
        results = run(a.api, a.opcua, a.trusted_certs, a.expect_issuer)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({"tool": "preflight", "version": VERSION, "api": a.api,
                          "results": [r.as_dict() for r in results]}, indent=2))
    else:
        print(render(results, a.api))
    return 1 if any(r.status == FAIL for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
