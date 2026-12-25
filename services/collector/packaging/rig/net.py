"""The network of the install rig (brief 337): certificates made for one run, a TLS front for the local API, and an
HTTP CONNECT proxy that opens every connection and re-signs it, the way a plant firewall that inspects TLS does.

Everything listens on 127.0.0.1. No key or certificate is kept: they live in the run's temporary folder.
"""
from __future__ import annotations

import asyncio
import ipaddress
import ssl
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


@dataclass(frozen=True)
class Leaf:
    cert_file: Path
    key_file: Path

    def server_context(self) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert_file, self.key_file)
        return ctx


def _key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def _pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


class Authority:
    """A root certificate for this run, and the server certificates it signs."""

    def __init__(self, name: str, folder: Path) -> None:
        self.folder, self.name, self._key_ = Path(folder), name, _key()
        self.folder.mkdir(parents=True, exist_ok=True)
        self._cert = self._build(_name(name), self._key_.public_key(), ca=True)
        self.cert_file = self.folder / f"{name.replace(' ', '-')}.cer"
        self.cert_file.write_bytes(self._cert.public_bytes(serialization.Encoding.PEM))

    def _build(self, subject: x509.Name, public_key: Any, *, ca: bool, host: Optional[str] = None) -> x509.Certificate:
        now = datetime.now(timezone.utc)
        b = (x509.CertificateBuilder().subject_name(subject).issuer_name(_name(self.name)).public_key(public_key)
             .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(hours=1))
             .not_valid_after(now + timedelta(days=2))
             .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self._key_.public_key()), critical=False))
        usage = dict(digital_signature=True, content_commitment=False, key_encipherment=not ca, data_encipherment=False,
                     key_agreement=False, key_cert_sign=ca, crl_sign=ca, encipher_only=False, decipher_only=False)
        b = b.add_extension(x509.KeyUsage(**usage), critical=True)
        if host:
            names: list[x509.GeneralName] = [x509.DNSName(host)]
            if host == "localhost":
                names.append(x509.IPAddress(ipaddress.ip_address("127.0.0.1")))
            b = (b.add_extension(x509.SubjectAlternativeName(names), critical=False)
                 .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False))
        return b.sign(self._key_, hashes.SHA256())

    def leaf(self, host: str) -> Leaf:
        key = _key()
        cert = self._build(_name(host), key.public_key(), ca=False, host=host)
        cert_file, key_file = self.folder / f"{host}.pem", self.folder / f"{host}.key.pem"
        cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_file.write_bytes(_pem(key))
        return Leaf(cert_file, key_file)


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError, ssl.SSLError):
        pass
    finally:
        writer.close()


class Cloud:
    """The listeners, on one event loop in its own thread. ``cut()`` is the internet going away; ``restore()`` brings it
    back on the same ports."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, name="rig-network", daemon=True).start()
        self._listeners: list[tuple[Callable[..., Any], int, Optional[ssl.SSLContext]]] = []
        self._servers: list[asyncio.AbstractServer] = []
        self._writers: set[asyncio.StreamWriter] = set()
        self.tunnels: list[str] = []                 # every "host:port" the proxy was asked for

    def _do(self, coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(30)

    async def _listen(self, handler: Callable[..., Any], port: int, tls: Optional[ssl.SSLContext]) -> int:
        async def tracked(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            self._writers.add(writer)
            try:
                await handler(reader, writer)
            except (ConnectionError, OSError, ssl.SSLError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                pass
            finally:
                self._writers.discard(writer)
                writer.close()

        server = await asyncio.start_server(tracked, "127.0.0.1", port, ssl=tls)
        self._servers.append(server)
        return server.sockets[0].getsockname()[1]

    def _open(self, handler: Callable[..., Any], port: int = 0, tls: Optional[ssl.SSLContext] = None) -> int:
        port = self._do(self._listen(handler, port, tls))
        self._listeners.append((handler, port, tls))
        return port

    def https_hello(self, leaf: Leaf) -> int:
        """A tiny HTTPS server that answers 200 to anything (for checking who trusts what)."""
        async def hello(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            await writer.drain()

        return self._open(hello, tls=leaf.server_context())

    def tls_front(self, leaf: Leaf, to_port: int, *, port: int = 0) -> int:
        """HTTPS in, the local API's plain HTTP out."""
        async def front(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", to_port)
            await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

        return self._open(front, port, leaf.server_context())

    def inspecting_proxy(self, leaf_for: Callable[[str], Leaf], upstream: Callable[[str, int], tuple[str, int]],
                         upstream_ca: Path, *, port: int = 0) -> int:
        """CONNECT host:port, then TLS is ended here with a certificate of our own and opened again towards the server."""
        async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            head = await reader.readuntil(b"\r\n\r\n")
            method, target = head.split(b"\r\n", 1)[0].decode("latin-1").split()[:2]
            if method != "CONNECT":
                writer.write(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return await writer.drain()
            host, _, number = target.rpartition(":")
            self.tunnels.append(target)
            to_host, to_port = upstream(host, int(number))
            up_reader, up_writer = await asyncio.open_connection(
                to_host, to_port, ssl=ssl.create_default_context(cafile=str(upstream_ca)), server_hostname=host)
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            await writer.start_tls(leaf_for(host).server_context())
            await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

        return self._open(proxy, port)

    def cut(self) -> None:
        async def down() -> None:
            for server in self._servers:
                server.close()
            self._servers.clear()
            for writer in list(self._writers):
                writer.transport.abort()

        self._do(down())

    def restore(self) -> None:
        for handler, port, tls in self._listeners:
            self._do(self._listen(handler, port, tls))

    def close(self) -> None:
        self.cut()
        self.loop.call_soon_threadsafe(self.loop.stop)
