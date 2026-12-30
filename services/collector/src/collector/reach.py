"""`collector reach <address>` (brief 378): before the visit becomes a connection, can this PC read this machine?

Needs no config, no API key, no internet and no service. It talks to the one address given and nothing else: at most
the seven protocol ports below, one connection at a time, and it gives up after a minute. Only reads. It writes one
small text file the person can send; a password is asked for, never taken on the command line and never written.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence
from urllib.parse import urlsplit

from parser.tagmap import TagRecord, suggest_from_tags
from parser.tagmap.rules import tokens

from collector import __version__

LIMIT_S = 60.0
CONNECT_S = 3.0
PORTS: dict[int, str] = {4840: "opcua", 8883: "mqtts", 1883: "mqtt", 44818: "rockwell", 102: "siemens", 502: "modbus",
                         5007: "mitsubishi"}
NAMES = {"opcua": "OPC UA", "mqtt": "MQTT", "mqtts": "MQTT over TLS", "rockwell": "Rockwell Logix (EtherNet/IP)",
         "siemens": "Siemens S7", "modbus": "Modbus TCP", "mitsubishi": "Mitsubishi MC"}
KINDS = tuple(NAMES)
SHOWN = 5                      # tags (and values) put in the report
BROWSE_NODES = 500
VALUE_CHARS = 40
PROBE_ADDRESS = {"siemens": "M0.0", "modbus": "hr:0", "mitsubishi": "D0"}   # one read proves the device answers
YES, IF, NO = "WE CAN READ THIS", "WE CAN, IF ...", "WE CANNOT TODAY"


@dataclass
class Options:
    kind: Optional[str] = None
    user: Optional[str] = None
    password: Optional[str] = None
    security: Optional[str] = None             # e.g. "Basic256Sha256,SignAndEncrypt"
    certificate: Optional[str] = None
    private_key: Optional[str] = None
    ca_file: Optional[str] = None
    tags: Sequence[str] = ()
    topics: Sequence[str] = ()
    slot: Optional[int] = None
    listen_s: float = 8.0


@dataclass
class Result:
    verdict: str = NO
    lines: list[str] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)          # what has to happen for "we can, if"
    emit: Callable[[str], None] = print

    def say(self, text: str) -> None:
        self.lines.append(text)
        self.emit(text)


def parse_address(address: str) -> tuple[str, Optional[int], Optional[str]]:
    """(host, port, kind) from "host", "host:port", "opc.tcp://host:port/path" or "mqtt(s)://host:port"."""
    text = address.strip()
    scheme = text.split("://", 1)[0].lower() if "://" in text else ""
    kind = {"opc.tcp": "opcua", "mqtt": "mqtt", "mqtts": "mqtts"}.get(scheme)
    if scheme and not kind:
        raise ValueError(f"I do not know addresses that start with {scheme}://")
    u = urlsplit(text if scheme else f"//{text}")
    if not u.hostname:
        raise ValueError("give the device's IP address or name, for example 192.168.0.10")
    if "/" in u.hostname or "-" in u.path or (not scheme and u.path):
        raise ValueError("give one device, not a range of addresses: this never scans a network")
    return u.hostname, u.port, kind


def _short(value: Any) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= VALUE_CHARS else text[:VALUE_CHARS - 3] + "..."


def _dtype(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return "BOOL"
    if isinstance(value, int):
        return "DINT"
    if isinstance(value, float):
        return "REAL"
    return "STRING" if isinstance(value, str) else None


def likely_tags(found: Sequence[tuple[str, str, Any]]) -> list[tuple[str, str, str, Any]]:
    """(role words, name, address, value) for the tags that look like a state or a counter. Fixed naming rules
    (`parser.tagmap`); "state" and "status" numbers count as a state too."""
    records = [TagRecord(address=a, name=name.rsplit("/", 1)[-1], data_type=_dtype(v), path=name,
                         machine=name.rsplit("/", 1)[0] if "/" in name else "") for a, name, v in found]
    picked: dict[str, str] = {}
    for m in suggest_from_tags(records).machines:
        for role, words in (("run_state", "looks like running state"), ("good_count", "looks like a part counter")):
            if (c := m.best(role)) is not None:
                picked.setdefault(c.address, words)
    for r, (_a, _n, v) in zip(records, found):
        words = set(tokens("/".join(r.path.split("/")[-2:])))       # Sparkplug names them "Counts/Good"
        if {"count", "counts"} & words and {"good", "part", "parts"} & words and _dtype(v) in ("DINT", "REAL"):
            picked.setdefault(r.address, "looks like a part counter")
        if {"state", "status"} & set(tokens(r.name)) and _dtype(v) in ("DINT", "STRING", "BOOL"):
            picked.setdefault(r.address, "looks like a machine state")
    order = sorted((x for x in found if x[0] in picked), key=lambda x: "counter" in picked[x[0]])
    return [(picked[a], name, a, v) for a, name, v in order]


def _show_tags(out: Result, found: Sequence[tuple[str, str, Any]]) -> None:
    likely = likely_tags(found)
    for words, name, _a, value in likely[:SHOWN]:
        out.say(f"  {name} = {_short(value)}  ({words})")
    if not any("state" in w for w, *_ in likely):
        out.say("  No tag name here looks like a running state. Ask which tag (or signal) says the machine runs.")
    if not any("counter" in w for w, *_ in likely):
        out.say("  No tag name here looks like a part counter. Ask whether the machine counts parts, and where.")


async def port_answers(host: str, port: int) -> str:
    """"open", "refused" (something is there, nothing listens), "silent" (no answer) or "unknown_host"."""
    try:
        _r, w = await asyncio.wait_for(asyncio.open_connection(host, port), CONNECT_S)
    except asyncio.TimeoutError:
        return "silent"
    except ConnectionRefusedError:
        return "refused"
    except OSError as e:
        return "unknown_host" if type(e).__name__ == "gaierror" else "silent"
    w.close()
    try:
        await w.wait_closed()
        await asyncio.sleep(0.1)          # let the device drop it before the next one: one connection at a time
    except OSError:
        pass
    return "open"


# ---- OPC UA -------------------------------------------------------------------------------------

def _policy(endpoint: Any) -> str:
    policy = str(endpoint.SecurityPolicyUri).rsplit("#", 1)[-1].replace("_", "")
    mode = endpoint.SecurityMode.name.rstrip("_")
    return "None" if policy == "None" else f"{policy},{mode}"


async def _offered(url: str) -> tuple[list[str], set[str]]:
    """Security settings and login kinds the server offers (a discovery request: no session, no login)."""
    from asyncua import Client

    endpoints = await Client(url, timeout=CONNECT_S * 2).connect_and_get_server_endpoints()
    settings = sorted({_policy(e) for e in endpoints}, key=lambda s: (s != "None", "Encrypt" not in s, s))
    logins = {t.TokenType.name for e in endpoints for t in e.UserIdentityTokens or []}
    return settings, logins


def _refusal(e: BaseException) -> str:
    """"login", "certificate" or "" from the server's status, never from its message text."""
    cause = e.__cause__ or e
    name = type(cause).__name__
    if any(s in name for s in ("UserAccessDenied", "IdentityToken", "UserSignature")):
        return "login"
    if any(s in name for s in ("Certificate", "SecurityChecks", "SecurityPolicy", "SecurityMode")):
        return "certificate"
    return ""


async def _opcua(host: str, port: int, url: str, o: Options, out: Result) -> None:
    from collector.sources.opcua import OpcuaSource

    try:
        settings, logins = await _offered(url)
    except Exception as e:
        out.say(f"  Something listens on port {port} but it did not answer as an OPC UA server ({type(e).__name__}).")
        out.todo.append("check the address and port with whoever runs the OPC UA server")
        return
    out.say(f"  It is an OPC UA server. Security it offers: {', '.join(settings) or 'none listed'}.")
    out.say("  Logins it offers: " + ", ".join(sorted({"Anonymous": "no login", "UserName": "user and password",
                                                       "Certificate": "certificate"}.get(t, t) for t in logins)) + ".")
    security = o.security or ("None" if "None" in settings else settings[0] if settings else "None")
    if security != "None" and not (o.certificate and o.private_key):
        out.say(f"  Security setting: it will not talk without one ({security}). This check has no certificate.")
        out.verdict = IF
        out.todo.append(f"the server's administrator trusts our certificate (security {security}); run this again with "
                        "--certificate and --private-key")
        return
    if not o.user and "Anonymous" not in logins and "UserName" in logins:
        out.say("  A login is needed. Run this again with --user (you are asked for the password).")
        out.verdict = IF
        out.todo.append("a read-only user and password on the OPC UA server")
        return
    source = OpcuaSource(url, username=o.user, password=o.password, security=security, certificate=o.certificate,
                         private_key=o.private_key, request_timeout_s=CONNECT_S * 2, browse_depth=4)
    try:
        await source.connect()
    except Exception as e:
        why = _refusal(e)
        if why == "login":
            out.say("  The server refused the login (wrong user or password, or a login is required).")
            out.verdict = IF
            out.todo.append("a working read-only user and password on the OPC UA server")
        elif why == "certificate":
            out.say("  The server refused our certificate or security setting.")
            out.verdict = IF
            out.todo.append("the server's administrator trusts our certificate (move it from rejected to trusted)")
        else:
            out.say(f"  The server did not let this PC in ({type(e.__cause__ or e).__name__}).")
            out.todo.append("check the server's log for why it refused this PC")
        return
    try:
        out.say(f"  Connected with security {security}" + (" and a login." if o.user else " and no login."))
        await _opcua_tags(source, out)
    finally:
        await source.close()


async def _opcua_tags(source: Any, out: Result) -> None:
    leaves: list[Any] = []

    async def walk(node_id: str, prefix: str, depth: int) -> None:
        # bounded: a large server is not walked to the end just to answer "can we read it"
        for child, bname in await source._session.browse(node_id):
            if len(leaves) >= BROWSE_NODES:
                return
            if child.startswith("i="):                     # the standard Server tree
                continue
            name = bname.split(":", 1)[-1]
            path = f"{prefix}/{name}" if prefix else name
            kids = await source._session.browse(child) if depth > 1 else []
            if kids:
                await walk(child, path, depth - 1)
            else:
                leaves.append((child, path))

    await walk("i=85", "", 4)
    if not leaves:
        out.say("  It answers, but shows this login no tags.")
        out.verdict = IF
        out.todo.append("the machine's tags are made visible to this user on the OPC UA server")
        return
    values = await source.read([a for a, _n in leaves])
    good = [(a, n, v.value) for (a, n), v in zip(leaves, values) if v.good]
    out.say(f"  Read {len(good)} of {len(leaves)} tags it listed"
            + (f" (stopped listing at {BROWSE_NODES})." if len(leaves) >= BROWSE_NODES else "."))
    if not good:
        out.verdict = IF
        out.todo.append("this user is given read access to the machine's tags")
        return
    out.verdict = YES
    _show_tags(out, good)
    shown = [a for _w, _n, a, _v in likely_tags(good)[:SHOWN]]
    if shown and await source._session.check_read_only(shown):
        out.say("  Note: this login could also WRITE some of these tags. We never write, and we will not connect "
                "for real until the login is read only.")
        out.verdict = IF
        out.todo.append("a login that can only read")


# ---- MQTT ---------------------------------------------------------------------------------------

async def _mqtt(host: str, port: int, tls: bool, o: Options, out: Result) -> None:
    from collector.mqtt.client import ReadOnlyMqttClient
    from collector.mqtt.config import BrokerConfig
    from collector.sources.mqtt import MqttSource

    broker = BrokerConfig(host=host, port=port, tls=tls, client_id=f"reach-{int(time.time())}", username=o.user,
                          ca_file=Path(o.ca_file) if o.ca_file else None, persistent_session=False)
    refused: list[str] = []

    def client(cfg: Any, password: Optional[str]) -> ReadOnlyMqttClient:
        c = ReadOnlyMqttClient(cfg, password)
        handled = c._paho.on_connect

        def on_connect(cl, userdata, flags, reason_code, properties=None):
            if getattr(reason_code, "is_failure", False):
                refused.append(str(reason_code))
            handled(cl, userdata, flags, reason_code, properties)

        c._paho.on_connect = on_connect
        return c

    topics = list(o.topics) or None
    source = MqttSource(broker, password=o.password, client_factory=client, **({"topics": topics} if topics else {}))
    live = client(broker, o.password)
    live.start(source.topics, source.on_message)
    try:
        for _ in range(int(CONNECT_S * 2 / 0.1)):
            if live.connected.is_set() or refused:
                break
            await asyncio.sleep(0.1)
        if refused:
            out.say("  It is an MQTT broker and it refused us: " + (
                "a login is needed, or this one is wrong." if re.search(r"auth|user|password", refused[0], re.I)
                else "see the broker's log."))
            out.verdict = IF
            out.todo.append("a subscribe-only user and password on the broker")
            return
        if not live.connected.is_set():
            out.say(f"  Port {port} is open but no MQTT broker answered"
                    + (" over TLS (try --ca-file with the plant's certificate authority)." if tls else "."))
            out.todo.append("check the address, port and certificate with whoever runs the broker")
            return
        out.say(f"  It is an MQTT broker and it let this PC subscribe ({'TLS' if tls else 'no TLS'}). "
                f"Listening {o.listen_s:.0f} seconds.")
        await asyncio.sleep(o.listen_s)
        nodes = await source.browse()
        if not nodes:
            out.say("  Nothing arrived on the topics listened to" + (
                " (Sparkplug B). If the machine publishes plain topics, run again with --topic." if not topics else "."))
            out.verdict = IF
            out.todo.append("something publishes the machine's values to this broker, and we know the topic")
            return
        values = await source.read([n.address for n in nodes])
        good = [(n.address, n.address, v.value) for n, v in zip(nodes, values) if v.good]
        out.say(f"  Heard {len(good)} values.")
        out.verdict = YES
        _show_tags(out, good)
    finally:
        live.stop()


# ---- direct PLC ---------------------------------------------------------------------------------

SWITCH_ON = {
    "rockwell": "the controls engineer gives the tag names, with External Access not set to None",
    "siemens": "the controls engineer enables 'Permit access with PUT/GET communication' and a non-optimised data block",
    "modbus": "whoever set up Modbus gives the register numbers of the state and the counter",
    "mitsubishi": "the controls engineer opens an SLMP / MC protocol (3E, binary) port and gives the device numbers",
}


async def _plc(kind: str, host: str, port: int, o: Options, out: Result) -> None:
    from collector.sources.plc import PlcBadAddress, PlcError, make_plc_source

    spec: dict[str, Any] = {"host": host, "port": port, "timeout_s": CONNECT_S}
    if kind in ("rockwell", "siemens"):
        if o.slot is not None:
            spec["slot"] = o.slot
        elif kind == "siemens":
            spec["slot"] = 1                                   # S7-1200 / 1500; an S7-300 is retried at 2
    source = make_plc_source(kind, spec)
    try:
        try:
            await source.connect()
        except PlcError as e:
            if kind != "siemens" or o.slot is not None:
                raise
            source = make_plc_source(kind, {**spec, "slot": 2})
            await source.connect()
        out.say(f"  It answers as {NAMES[kind]}.")
        tags = list(o.tags)[:SHOWN]
        if not tags:
            if kind in PROBE_ADDRESS:
                got = (await source.read([PROBE_ADDRESS[kind]]))[0]
                if not got.good:
                    out.say("  It refused a test read.")
                    out.verdict = IF
                    out.todo.append(SWITCH_ON[kind])
                    return
                out.say("  A test read worked.")
            out.say("  This protocol cannot list tag names. Run again with --tag for the running state and the counter.")
            out.verdict = IF
            out.todo.append(SWITCH_ON[kind])
            return
        values = await source.read(tags)
        for v in values:
            out.say(f"  {v.address} = {_short(v.value)}" if v.good else f"  {v.address}: could not be read")
        if all(v.good for v in values):
            out.verdict = YES
            _show_tags(out, [(v.address, v.address, v.value) for v in values])
        else:
            out.verdict = IF
            out.todo.append("the tag names that could not be read are checked; " + SWITCH_ON[kind])
    except PlcBadAddress as e:
        out.say(f"  {e.message}")
        out.todo.append("give the tag in the form shown above")
    except PlcError as e:
        out.say(f"  Port {port} is open, but it would not talk {NAMES[kind]} ({type(e).__name__}).")
        out.verdict = IF
        out.todo.append(SWITCH_ON[kind] + "; check the slot with --slot")
    finally:
        await source.close()


# ---- the check ----------------------------------------------------------------------------------

async def _check(address: str, o: Options, out: Result, ports: dict[int, str]) -> None:
    host, port, scheme = parse_address(address)
    kind = o.kind or scheme
    if port is None and kind:
        port = next((p for p, k in ports.items() if k == kind), None)
    if port is not None:
        candidates = {port: kind or ports.get(port)}
        if candidates[port] is None:
            out.say(f"Port {port} is not one we know. Say what it is with --kind ({', '.join(KINDS)}).")
            return
    else:
        candidates = dict(ports)
    states: dict[int, str] = {}
    for p, k in candidates.items():                          # one at a time
        states[p] = await port_answers(host, p)
        if states[p] == "unknown_host":
            out.say(f"This PC does not know the name {host}. Use the IP address.")
            return
        if states[p] == "open":
            out.say(f"{host} answers on port {p} ({NAMES[k]}).")
            url = address.strip() if scheme == "opcua" and parse_address(address)[1] else f"opc.tcp://{host}:{p}"
            url = re.sub(r"(?<=://)[^/@]*@", "", url)        # never keep a password typed into the address
            if k == "opcua":
                await _opcua(host, p, url, o, out)
            elif k in ("mqtt", "mqtts"):
                await _mqtt(host, p, k == "mqtts", o, out)
            else:
                await _plc(k, host, p, o, out)
            return
    asked = ", ".join(str(p) for p in states)
    if "refused" in states.values():
        out.say(f"{host} is there, but nothing listens on port {asked}.")
        out.todo.append("switch on the OPC UA server, MQTT broker or PLC protocol, or give its port as address:port")
    else:
        out.say(f"No answer from {host} on port {asked}.")
        out.todo.append("check the address, the cable, and that this PC is on the same network as the device "
                        "(a firewall may also be silent)")


def reach(address: str, options: Optional[Options] = None, *, out_path: Optional[Path] = None,
          emit: Callable[[str], None] = print, ports: Optional[dict[int, str]] = None, limit_s: float = LIMIT_S) -> int:
    """Run the check, print it, write the file. 0 we can read it, 1 we can if, 2 we cannot today."""
    o = options or Options()
    out = Result(emit=emit)
    started = datetime.now(timezone.utc)
    out.say(f"collector reach {__version__}, {started:%Y-%m-%d %H:%M} UTC. Read only: nothing is changed on the device.")

    async def run() -> None:
        await asyncio.wait_for(_check(address, o, out, ports or PORTS), limit_s)

    try:
        asyncio.run(run())
    except asyncio.TimeoutError:
        out.verdict = NO
        out.say(f"Stopped after {limit_s:.0f} seconds: the device never finished answering.")
        out.todo.append("try again; if it repeats, give the exact address:port and --kind")
    except ValueError as e:
        out.say(str(e))
    except Exception as e:                                   # only the type: a message may hold anything
        out.verdict = NO
        out.say(f"The check failed ({type(e).__name__}).")
        out.todo.append("send us this file")
    out.say("")
    out.say(f"RESULT: {out.verdict}")
    for t in out.todo:
        out.say(f"  - {t}")
    path = Path(out_path or f"reach-{started:%Y%m%d-%H%M%S}.txt")
    try:
        path.write_text("\n".join(out.lines) + "\n", encoding="utf-8")
        emit(f"Saved {path.resolve()} - this is the file to send us. It holds no password or key.")
    except OSError as e:
        emit(f"Could not save the file ({type(e).__name__}); copy the text above instead.")
    return {YES: 0, IF: 1, NO: 2}[out.verdict]


def add_parser(sub: Any) -> None:
    p = sub.add_parser("reach", help="can this PC read this machine? One address, read only, no setup needed")
    p.add_argument("address", help="the device: 192.168.0.10, host:port, opc.tcp://... or mqtt(s)://...")
    p.add_argument("--kind", choices=KINDS, help="what listens there, when the port is not the usual one")
    p.add_argument("--user", help="login name; the password is asked for, not given here")
    p.add_argument("--security", help='OPC UA, e.g. "Basic256Sha256,SignAndEncrypt"')
    p.add_argument("--certificate")
    p.add_argument("--private-key")
    p.add_argument("--ca-file", help="MQTT over TLS: the plant's certificate authority")
    p.add_argument("--tag", action="append", default=[], help="direct PLC: a tag or register to read (up to 5)")
    p.add_argument("--topic", action="append", default=[], help="MQTT: a topic filter (default: Sparkplug B)")
    p.add_argument("--slot", type=int, help="Rockwell / Siemens CPU slot")
    p.add_argument("--out", help="where to write the file (default: here, reach-<date>.txt)")


def command(args: Any, ask_secret: Callable[[str], str]) -> int:
    o = Options(kind=args.kind, user=args.user, security=args.security, certificate=args.certificate,
                private_key=args.private_key, ca_file=args.ca_file, tags=args.tag, topics=args.topic, slot=args.slot)
    if args.user:
        o.password = ask_secret(f"Password for {args.user} (input hidden): ").rstrip("\r\n")
    return reach(args.address, o, out_path=Path(args.out) if args.out else None)


__all__ = ["LIMIT_S", "Options", "add_parser", "command", "likely_tags", "parse_address", "reach"]
