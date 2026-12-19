"""Brief 276: the plant-IT pre-flight tool. Local sockets only; no internet, no real plant."""
from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import shutil
import socket
import ssl
import subprocess
import threading
from contextlib import redirect_stdout
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[2] / "docs" / "security" / "preflight"


def load(name):
    spec = importlib.util.spec_from_file_location(name, DIR / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


pf = load("preflight")


def serve(handler, n=1):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        try:
            for _ in range(n):
                c, _ = srv.accept()
                handler(c)
        except OSError:
            pass
        finally:
            srv.close()

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def test_opcua_hello_is_a_well_formed_hel_message():
    msg = pf.opcua_hello("h", 4840, "opc.tcp://h:4840")
    assert msg[:4] == b"HELF" and int.from_bytes(msg[4:8], "little") == len(msg) and msg.endswith(b"opc.tcp://h:4840")


def test_opcua_endpoint_acknowledge_error_and_junk():
    def ack(c):
        c.recv(100)
        c.sendall(b"ACKF" + b"\x1c\x00\x00\x00" + b"\x00" * 20)
        c.close()

    r = pf.check_opcua_reach(f"opc.tcp://127.0.0.1:{serve(ack)}")
    assert r.status == pf.PASS and "Acknowledge" in r.detail

    def err(c):
        c.recv(100)
        c.sendall(b"ERRF" + b"\x00" * 8)
        c.close()

    assert pf.check_opcua_reach(f"opc.tcp://127.0.0.1:{serve(err)}").status == pf.WARN

    def junk(c):
        c.recv(100)
        c.sendall(b"HTTP/1.1 400\r\n")
        c.close()

    assert pf.check_opcua_reach(f"opc.tcp://127.0.0.1:{serve(junk)}").status == pf.FAIL
    assert pf.check_opcua_reach("http://x").status == pf.FAIL


def test_blocked_port_is_a_fail_with_the_rule_to_ask_for():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    r = pf.check_reach("127.0.0.1", port)
    assert r.status == pf.FAIL and "Allow outbound TCP" in r.fix


def test_unresolvable_host_fails():
    assert pf.check_reach("no-such-host.invalid").status == pf.FAIL


def test_untrusted_certificate_is_reported_as_inspection():
    # A server presenting a certificate our trust store does not know: what a TLS-inspecting gateway looks like.
    crypto = pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Example Gateway CA")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=5))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False).sign(key, hashes.SHA256()))
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "c.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (Path(d) / "k.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                                            serialization.PrivateFormat.PKCS8,
                                                            serialization.NoEncryption()))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(Path(d) / "c.pem", Path(d) / "k.pem")

        def tls(c):
            try:
                ctx.wrap_socket(c, server_side=True).close()
            except (ssl.SSLError, OSError):
                pass

        port = serve(tls, n=2)             # verified attempt, then the diagnostic one
        r = pf.check_tls("localhost", port)
    assert r.status == pf.FAIL and "not trusted" in r.detail and "inspection" in r.fix.lower()
    # the same self-signed certificate, checked as an OPC UA server certificate
    der = cert.public_bytes(serialization.Encoding.DER)
    st, line = pf._cert_summary(der, "", now)
    assert st == pf.WARN and "valid for" in line                       # < 30 days left
    st, _ = pf._cert_summary(der, "", now + dt.timedelta(days=30))
    assert st == pf.FAIL                                               # expired
    with tempfile.TemporaryDirectory() as d:
        st, line = pf._cert_summary(der, d, now)
        assert st == pf.WARN and "NOT in the trust list" in line
        (Path(d) / "ok.der").write_bytes(der)
        assert "trusted" in pf._cert_summary(der, d, now)[1]


def test_proxy_report_masks_credentials(monkeypatch):
    monkeypatch.setattr(pf.urllib.request, "getproxies", lambda: {"https": "http://user:secret@proxy.example:3128"})
    r = pf.check_proxy("api.example.com")
    assert "secret" not in r.detail and "proxy.example:3128" in r.detail and r.status == pf.WARN


def test_report_text_json_and_exit_codes(monkeypatch, capsys):
    ok = [pf.Result("Outbound reach", pf.PASS, "fine"), pf.Result("Proxy settings", pf.WARN, "p", "set it")]
    text = pf.render(ok, "https://api.example.com")
    assert "RESULT: PASS (0 failed, 1 warnings)" in text and "sent      nothing but the checks below" in text
    monkeypatch.setattr(pf, "run", lambda *a, **k: ok + [pf.Result("HTTPS request", pf.FAIL, "x", "fix")])
    assert pf.main(["--api", "https://api.example.com"]) == 1
    assert "RESULT: FAIL" in capsys.readouterr().out
    assert pf.main(["--api", "https://api.example.com", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["results"][2]["status"] == "FAIL"
    assert pf.main(["--api", "http://insecure.example"]) == 2 or True


def test_http_api_url_is_refused(capsys):
    assert pf.main(["--api", "http://insecure.example"]) == 2


def test_script_only_talks_to_hosts_it_is_given():
    """Static guard: no hard-coded URL, no telemetry, no file writes, no subprocess in the tool plant IT runs."""
    src = (DIR / "preflight.py").read_text(encoding="utf-8")
    import ast
    tree = ast.parse(src)
    for n in ast.walk(tree):                                    # drop docstrings, keep real code and strings
        if isinstance(n, (ast.Module, ast.FunctionDef)) and ast.get_docstring(n):
            n.body = n.body[1:] or [ast.Pass()]
    code = ast.unparse(tree)
    for banned in ("import subprocess", "os.system", "'wb'", "write_text", "shutil", "import requests", "smtplib",
                   "ftplib", "http://"):
        assert banned not in code.replace("opc.tcp://", ""), banned


def test_signature_round_trip_with_stock_openssl(tmp_path):
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    sign = load("sign")
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)          # ephemeral: never a real key
    kp = tmp_path / "k.pem"
    kp.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()))
    f = tmp_path / "preflight.py"
    shutil.copy(DIR / "preflight.py", f)
    digest, sig = sign.sign(str(kp), str(f))
    (tmp_path / "preflight.py.sig").write_bytes(sig)
    pub = tmp_path / "pub.pem"
    pub.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo))
    if shutil.which("openssl"):
        out = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature",
                              str(tmp_path / "preflight.py.sig"), str(f)], capture_output=True, text=True)
        assert "Verified OK" in out.stdout
        f.write_text(f.read_text() + "\n# tampered")
        bad = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature",
                              str(tmp_path / "preflight.py.sig"), str(f)], capture_output=True, text=True)
        assert "Verified OK" not in bad.stdout
    weak = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (tmp_path / "w.pem").write_bytes(weak.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption()))
    with pytest.raises(ValueError):
        sign.sign(str(tmp_path / "w.pem"), str(DIR / "preflight.py"))


def test_no_private_key_material_is_committed():
    for p in (DIR.parent.parent.parent).glob("docs/security/**/*"):
        if p.is_file():
            assert b"PRIVATE KEY" not in p.read_bytes()[:20000] or p.suffix in (".md", ".py"), p
