"""Read-only OPC UA session for setting up a connection: browse the address space, read tags, preview values.

Nothing here can change the plant. The asyncua client lives in a private slot and is never handed out, no
asyncua `Node` leaves this module, and `write_value` / `call_method` exist only to raise `WriteRefused`.
tests/test_readonly.py scans the source for write or method-call APIs.

Security: None, Sign and SignAndEncrypt (Basic256Sha256), anonymous or username or client-certificate login, and an
optional pinned server certificate so a replaced certificate is reported instead of silently trusted.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from .errors import OpcuaSecurityRejected, OpcuaServerCertChanged, OpcuaUnreachable, WriteRefused
from .models import Sample, Tag

log = logging.getLogger("integrations.plantkit")

SECURITY_MODES = ("None", "Sign", "SignAndEncrypt")
MAX_PREVIEW_SECONDS = 300          # the wizard previews five minutes
MAX_PREVIEW_TAGS = 500
MAX_BROWSE_NODES = 20_000
_WRITE_BITS = (1, 3, 5, 6)         # CurrentWrite, HistoryWrite, StatusWrite, TimestampWrite
_SECURITY_STATUS = ("BadSecurity", "BadCertificate", "BadUserAccessDenied", "BadIdentityToken", "BadUserSignature",
                    "BadApplicationSignature", "BadSecureChannel", "BadIdentityTokenRejected", "BadIdentityTokenInvalid")


@dataclass(frozen=True, slots=True)
class OpcuaTarget:
    """Where and how to connect. Secrets are passed in by the caller from its own env; none are stored here."""
    endpoint: str
    security: str = "None"                       # None | Sign | SignAndEncrypt
    username: Optional[str] = None
    password: Optional[str] = None
    client_certificate: Optional[str] = None     # path, PEM or DER: the application certificate (also usable as the login)
    client_private_key: Optional[str] = None
    user_certificate: Optional[str] = None       # certificate used as the login, when it differs
    user_private_key: Optional[str] = None
    pinned_server_sha256: Optional[str] = None   # hex fingerprint of the server certificate we trust
    timeout: float = 10.0

    def __post_init__(self) -> None:
        if self.security not in SECURITY_MODES:
            raise ValueError(f"security must be one of {SECURITY_MODES}")
        if self.security != "None" and not (self.client_certificate and self.client_private_key):
            raise ValueError("Sign and SignAndEncrypt need a client certificate and private key")
        if self.username and self.password is None:
            raise ValueError("a username needs a password")


def _utc(ts: Optional[datetime]) -> Optional[datetime]:
    if ts is None:
        return None
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def _is_security_error(e: BaseException) -> bool:
    name = getattr(getattr(e, "code", None), "name", None) or type(e).__name__
    text = f"{name} {e}"
    return any(s in text for s in _SECURITY_STATUS)


def _wrap(e: BaseException, endpoint: str) -> Exception:
    if isinstance(e, (OpcuaSecurityRejected, OpcuaServerCertChanged, OpcuaUnreachable)):
        return e
    if _is_security_error(e):
        return OpcuaSecurityRejected(
            "The server refused the security mode, user or certificate.", details={"endpoint": endpoint, "status": type(e).__name__})
    return OpcuaUnreachable(f"No answer from the OPC UA server ({type(e).__name__}).", details={"endpoint": endpoint})


async def server_certificate_fingerprint(endpoint: str, timeout: float = 10.0) -> Optional[str]:
    """SHA-256 of the certificate the server offers on its secured endpoints (None if it offers none).

    Used by the wizard to show "this is the certificate the server presented: trust it?" before pinning."""
    from asyncua import Client
    c = Client(endpoint, timeout=timeout)
    try:
        eps = await c.connect_and_get_server_endpoints()
    except Exception as e:
        raise _wrap(e, endpoint) from e
    for ep in eps:
        if ep.ServerCertificate:
            return fingerprint(bytes(ep.ServerCertificate))
    return None


class ReadOnlyOpcua:
    """`async with ReadOnlyOpcua(target) as plc:` then `browse`, `read`, `preview`, `writable`."""

    __slots__ = ("_t", "_c")

    def __init__(self, target: OpcuaTarget) -> None:
        self._t = target
        self._c: Any = None

    @property
    def endpoint(self) -> str:
        return self._t.endpoint

    @property
    def connected(self) -> bool:
        return self._c is not None

    async def __aenter__(self) -> "ReadOnlyOpcua":
        await self.connect()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.disconnect()

    async def connect(self) -> None:
        from asyncua import Client
        t = self._t
        if t.pinned_server_sha256 and t.security != "None":
            got = await server_certificate_fingerprint(t.endpoint, t.timeout)
            if got != t.pinned_server_sha256.lower():
                raise OpcuaServerCertChanged(
                    "The server's certificate is not the one that was trusted. If the plant renewed it on purpose, "
                    "trust the new one in the connection settings.",
                    details={"endpoint": t.endpoint, "expected": t.pinned_server_sha256.lower(), "got": got})
        c = Client(t.endpoint, timeout=t.timeout)
        try:
            if t.username:
                c.set_user(t.username)
                c.set_password(t.password or "")
            if t.security != "None":
                await c.set_security_string(
                    f"Basic256Sha256,{t.security},{t.client_certificate},{t.client_private_key}")
            if t.user_certificate:
                await c.load_client_certificate(t.user_certificate)
                if t.user_private_key:
                    await c.load_private_key(t.user_private_key)
            await c.connect()
        except Exception as e:
            try:
                await c.disconnect()
            except Exception:
                pass
            raise _wrap(e, t.endpoint) from e
        self._c = c
        log.info("plantkit.opcua.connected", extra={"endpoint": t.endpoint, "security": t.security})

    async def disconnect(self) -> None:
        c, self._c = self._c, None
        if c is not None:
            try:
                await c.disconnect()
            except Exception:
                pass

    async def reconnect(self, attempts: int = 5, delay: float = 0.5) -> None:
        """Drop the session and connect again, with doubling waits. Raises the last error if the server stays away."""
        await self.disconnect()
        last: Exception | None = None
        for i in range(max(1, attempts)):
            try:
                await self.connect()
                return
            except OpcuaServerCertChanged:
                raise                                       # a changed certificate needs a person, not a retry
            except (OpcuaUnreachable, OpcuaSecurityRejected) as e:
                last = e
                await asyncio.sleep(min(delay * (2 ** i), 30))
        assert last is not None
        raise last

    def _need(self) -> Any:
        if self._c is None:
            raise OpcuaUnreachable("Not connected to the OPC UA server.", details={"endpoint": self._t.endpoint})
        return self._c

    # ---- reads --------------------------------------------------------------------------------

    async def browse(self, root: str = "i=85", max_depth: int = 8, max_nodes: int = MAX_BROWSE_NODES) -> list[Tag]:
        """Every variable below `root` (default: Objects), as plain `Tag`s. Bounded by depth and node count."""
        from asyncua import ua
        c = self._need()
        tags: list[Tag] = []
        seen = 0
        frontier: list[tuple[Any, str, int]] = [(c.get_node(root), "", 0)]
        try:
            while frontier and seen < max_nodes:
                node, prefix, depth = frontier.pop(0)
                if depth >= max_depth:
                    continue
                for d in await node.get_children_descriptions():
                    seen += 1
                    nid = d.NodeId.to_string() if hasattr(d.NodeId, "to_string") else str(d.NodeId)
                    if nid == "i=2253":                       # the Server object: diagnostics, not machine tags
                        continue
                    name = d.BrowseName.Name or ""
                    path = f"{prefix}/{name}" if prefix else name
                    if d.NodeClass == ua.NodeClass.Variable:
                        tags.append(Tag(address=nid, name=name, path=path))
                    if d.NodeClass in (ua.NodeClass.Object, ua.NodeClass.Variable):
                        frontier.append((c.get_node(d.NodeId), path, depth + 1))
        except (ConnectionError, OSError, asyncio.TimeoutError) as e:
            raise _wrap(e, self._t.endpoint) from e
        return tags

    async def read(self, addresses: Sequence[str]) -> list[Sample]:
        c = self._need()

        async def one(a: str) -> Sample:
            now = datetime.now(timezone.utc)
            try:
                dv = await c.get_node(a).read_data_value(raise_on_bad_status=False)
            except (ConnectionError, OSError, asyncio.TimeoutError) as e:
                raise _wrap(e, self._t.endpoint) from e
            except Exception as e:                             # bad node id, access denied: the sample says so
                return Sample(a, None, False, type(e).__name__, None, now)
            st = getattr(dv, "StatusCode", None)
            good = bool(st.is_good()) if st is not None else True
            val = getattr(dv.Value, "Value", None) if good and dv.Value is not None else None
            return Sample(a, val, good, getattr(st, "name", "Good") if st is not None else "Good",
                          _utc(dv.SourceTimestamp or dv.ServerTimestamp), now)

        return list(await asyncio.gather(*(one(a) for a in addresses)))

    async def preview(self, addresses: Sequence[str], seconds: float = MAX_PREVIEW_SECONDS,
                      every: float = 1.0) -> dict[str, list[Sample]]:
        """Poll the chosen tags for up to five minutes and return each tag's values, for the wizard's preview."""
        if len(addresses) > MAX_PREVIEW_TAGS:
            raise ValueError(f"preview at most {MAX_PREVIEW_TAGS} tags at a time")
        seconds = min(max(seconds, 0.0), MAX_PREVIEW_SECONDS)
        out: dict[str, list[Sample]] = {a: [] for a in addresses}
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while True:
            for s in await self.read(addresses):
                out[s.address].append(s)
            if loop.time() + every > end:
                return out
            await asyncio.sleep(every)

    async def writable(self, addresses: Sequence[str]) -> list[str]:
        """Addresses this login could change. Anything returned here must be fixed on the server: the login is not read-only."""
        from asyncua import ua
        c = self._need()
        out = []
        for a in addresses:
            try:
                dv = await c.get_node(a).read_attribute(ua.AttributeIds.UserAccessLevel, raise_on_bad_status=False)
            except Exception:
                continue
            level = int(dv.Value.Value or 0) if dv.Value is not None else 0
            if any(level & (1 << b) for b in _WRITE_BITS):
                out.append(a)
        return out

    # ---- writes do not exist ------------------------------------------------------------------

    def write_value(self, *_a: object, **_k: object) -> None:
        raise WriteRefused("The connection kit is read-only toward plant systems.")

    def call_method(self, *_a: object, **_k: object) -> None:
        raise WriteRefused("The connection kit is read-only toward plant systems.")


__all__ = ["MAX_PREVIEW_SECONDS", "OpcuaTarget", "ReadOnlyOpcua", "SECURITY_MODES", "fingerprint",
           "server_certificate_fingerprint"]
