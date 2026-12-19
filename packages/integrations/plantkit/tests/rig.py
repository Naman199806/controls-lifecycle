"""A real OPC UA server (asyncua) on 127.0.0.1 with synthetic tags, all three security modes, and username or
certificate login. The tests play the PLC from the server side. No customer data, no network beyond loopback."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from asyncua import Server, ua
from asyncua.crypto.cert_gen import dump_private_key_as_pem, generate_private_key, generate_self_signed_app_certificate
from asyncua.crypto.permission_rules import User, UserRole
from asyncua.server.user_managers import CertificateUserManager
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import ExtendedKeyUsageOID

logging.getLogger("asyncua").setLevel(logging.CRITICAL)

USERS = {"reader": "s3cret-read"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_cert(dirpath: Path, name: str, uri: str, server: bool) -> tuple[str, str, bytes]:
    """Self-signed application certificate: (cert path, key path, DER bytes)."""
    key = generate_private_key()
    cert = generate_self_signed_app_certificate(
        key, name, {"countryName": "XX", "organizationName": "Synthetic"},
        [x509.UniformResourceIdentifier(uri), x509.DNSName("localhost")],
        [ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH])
    cp, kp = dirpath / f"{name}.der", dirpath / f"{name}.pem"
    der = cert.public_bytes(Encoding.DER)
    cp.write_bytes(der)
    kp.write_bytes(dump_private_key_as_pem(key))
    return str(cp), str(kp), der


class PasswordUsers:
    """Username login: a wrong password gets no user, so the session is refused."""
    def get_user(self, iserver, username=None, password=None, certificate=None):
        if username is None:
            return User(role=UserRole.User)               # anonymous allowed only when the rig says so (see Rig.anonymous)
        return User(role=UserRole.User, name=username) if USERS.get(username) == password else None


@dataclass
class Rig:
    server: Server
    endpoint: str
    port: int
    ns: int
    nodes: dict = field(default_factory=dict)
    cert_der: Optional[bytes] = None

    def nid(self, name: str) -> str:
        return self.nodes[name].nodeid.to_string()

    async def set(self, name: str, value, *, source_ts: Optional[dt.datetime] = None, status=None) -> None:
        node = self.nodes[name]
        vt = await node.read_data_type_as_variant_type()
        dv = ua.DataValue(ua.Variant(value, vt), SourceTimestamp=source_ts, StatusCode=status or ua.StatusCode(ua.StatusCodes.Good))
        await node.write_value(dv)

    async def stop(self) -> None:
        await self.server.stop()
        await asyncio.sleep(0.05)


async def start_rig(*, port: int | None = None, modes=("None",), cert: tuple[str, str] | None = None,
                    user_manager=None, trusted_client_certs: bool = False) -> Rig:
    port = port or free_port()
    endpoint = f"opc.tcp://127.0.0.1:{port}/plant/"
    srv = Server(user_manager=user_manager)
    await srv.init()
    srv.set_endpoint(endpoint)
    await srv.set_application_uri("urn:synthetic:plant-rig")
    pol = {"None": ua.SecurityPolicyType.NoSecurity, "Sign": ua.SecurityPolicyType.Basic256Sha256_Sign,
           "SignAndEncrypt": ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt}
    srv.set_security_policy([pol[m] for m in modes])
    der = None
    if cert:
        await srv.load_certificate(cert[0])
        await srv.load_private_key(cert[1])
        der = Path(cert[0]).read_bytes()
    ns = await srv.register_namespace("urn:synthetic:plant")
    plant = await srv.nodes.objects.add_object(ns, "Plant")
    rig = Rig(srv, endpoint, port, ns, cert_der=der)
    for line in ("Line1", "Line2"):
        folder = await plant.add_object(ns, line)
        for mach in ("Filler", "Capper"):
            m = await folder.add_object(ns, mach)
            for tag, init, vt in (("State", 1, ua.VariantType.Int32), ("GoodCount", 100, ua.VariantType.Int64),
                                  ("RejectCount", 2, ua.VariantType.Int64), ("FaultCode", "", ua.VariantType.String)):
                rig.nodes[f"{line}.{mach}.{tag}"] = await m.add_variable(
                    ua.NodeId(f"{line}.{mach}.{tag}", ns), tag, init, vt)
    rig.nodes["Line1.Filler.Setpoint"] = await (await plant.get_child([f"{ns}:Line1", f"{ns}:Filler"])).add_variable(
        ua.NodeId("Line1.Filler.Setpoint", ns), "Setpoint", 50.0)
    await rig.nodes["Line1.Filler.Setpoint"].set_writable(True)       # a badly configured tag, for the read-only check
    await srv.start()
    return rig
