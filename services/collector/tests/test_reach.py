"""Brief 378: `collector reach <address>` against simulated servers on 127.0.0.1 (synthetic data only)."""
import asyncio
import socket
import threading

import pytest
from asyncua import Server, ua

from collector import reach as r
from collector.service import main
from mqtt.mqtt_fixtures import EdgeNode, InProcessBroker, filler_dbirth, free_port, nbirth, topic
from opcua.opcua_testserver import start_server
from sources.plc.sims import CipSim, McSim, ModbusSim, S7Sim


class Loop:
    """A server's event loop on its own thread: reach runs its own loop in the test thread."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(30)

    def close(self):
        self.loop.call_soon_threadsafe(self.loop.stop)


@pytest.fixture
def loop():
    lp = Loop()
    yield lp
    lp.close()


def check(tmp_path, address, **kw):
    out: list[str] = []
    ports = kw.pop("ports", None)
    limit = kw.pop("limit_s", r.LIMIT_S)
    code = r.reach(address, r.Options(**kw), out_path=tmp_path / "reach.txt", emit=out.append, ports=ports, limit_s=limit)
    text = "\n".join(out)
    assert (tmp_path / "reach.txt").read_text(encoding="utf-8").strip() in text      # the file is what was shown
    return code, text


# ---- reachable ----------------------------------------------------------------------------------

def test_opcua_reachable_shows_state_and_counter_and_never_writes(loop, tmp_path):
    async def start():
        plc = await start_server()
        line = await plc.server.nodes.objects.add_object(plc.ns, "Capper")
        for name, v in (("Running", True), ("GoodCount", 41), ("Secret", "not-shown-anywhere")):
            await line.add_variable(ua.NodeId(f"Capper.{name}", plc.ns), name, v)
        return plc

    plc = loop.run(start())
    try:
        code, text = check(tmp_path, plc.endpoint, kind=None)
    finally:
        loop.run(plc.server.stop())
    assert code == 0 and "RESULT: WE CAN READ THIS" in text
    assert "It is an OPC UA server" in text and "None" in text
    assert "Capper/Running = True  (looks like running state)" in text
    assert "Capper/GoodCount = 41  (looks like a part counter)" in text
    assert "Filler3/State = 1  (looks like a machine state)" in text
    assert "not-shown-anywhere" not in text                                      # only the tags it names


def test_mqtt_sparkplug_reachable(tmp_path):
    broker = InProcessBroker().start()
    edge = EdgeNode(broker.port)
    stop = threading.Event()

    def publish():
        while not stop.wait(0.3):
            edge.publish(topic("NBIRTH"), nbirth())
            edge.publish(topic("DBIRTH", "Filler"), filler_dbirth(1))

    t = threading.Thread(target=publish, daemon=True)
    t.start()
    try:
        code, text = check(tmp_path, f"mqtt://127.0.0.1:{broker.port}", listen_s=1.5)
    finally:
        stop.set()
        t.join(5)
        edge.stop()
        broker.stop()
    assert code == 0, text
    assert "It is an MQTT broker" in text and "Status/State = RUNNING" in text
    assert "Counts/Good = 0  (looks like a part counter)" in text


@pytest.mark.parametrize("sim, kind, tags, expect", [
    (lambda: ModbusSim(holding={100: 1, 101: 7}), "modbus", ["hr:100", "hr:101"], "hr:101 = 7"),
    (lambda: McSim({("D", 100): 5}), "mitsubishi", ["D100"], "D100 = 5"),
    (lambda: S7Sim({1: bytearray([1, 0, 0, 9])}), "siemens", ["DB1.DBX0.0"], "DB1.DBX0.0 = True"),
    (lambda: CipSim({"Running": ("BOOL", True), "GoodCount": ("DINT", 3)}), "rockwell", ["Running", "GoodCount"],
     "GoodCount = 3  (looks like a part counter)"),
])
def test_direct_plc_reachable_reads_only(loop, tmp_path, sim, kind, tags, expect):
    plc = loop.run(sim().start())
    try:
        code, text = check(tmp_path, f"127.0.0.1:{plc.port}", kind=kind, tags=tags)
    finally:
        loop.run(plc.stop())
    assert code == 0, text
    assert expect in text
    assert plc.max_connections == 1
    assert set(plc.seen) <= {1, 2, 3, 4, 0x0401, 0xF0, 0x04, 0x52, 0x4C, 0x0A}       # read services only


def test_direct_plc_without_tags_is_can_if(loop, tmp_path):
    plc = loop.run(S7Sim().start())
    try:
        code, text = check(tmp_path, f"127.0.0.1:{plc.port}", kind="siemens")
    finally:
        loop.run(plc.stop())
    assert code == 1 and "RESULT: WE CAN, IF ..." in text and "PUT/GET" in text and "--tag" in text


def test_siemens_put_get_off_says_what_to_switch_on(loop, tmp_path):
    plc = loop.run(S7Sim(put_get=False).start())
    try:
        code, text = check(tmp_path, f"127.0.0.1:{plc.port}", kind="siemens")
    finally:
        loop.run(plc.stop())
    assert code == 1 and "PUT/GET" in text


# ---- wrong port, silence ------------------------------------------------------------------------

def test_wrong_port_is_cannot_today(tmp_path):
    port = free_port()
    code, text = check(tmp_path, f"127.0.0.1:{port}", kind="opcua")
    assert code == 2 and "RESULT: WE CANNOT TODAY" in text and f"nothing listens on port {port}" in text


def test_without_a_port_only_the_listed_ports_of_that_one_host_are_tried(tmp_path, monkeypatch):
    asked = []

    async def fake(host, port):
        asked.append((host, port))
        return "silent"

    monkeypatch.setattr(r, "port_answers", fake)
    code, text = check(tmp_path, "192.0.2.10")
    assert code == 2 and "No answer from 192.0.2.10" in text
    assert asked == [("192.0.2.10", p) for p in r.PORTS]


@pytest.mark.parametrize("address", ["192.168.0.0/24", "192.168.0.1-20", "ftp://10.0.0.1", ""])
def test_a_range_or_nonsense_is_refused_without_touching_the_network(tmp_path, monkeypatch, address):
    async def never(*_a):
        raise AssertionError("no connection for this")

    monkeypatch.setattr(r, "port_answers", never)
    code, text = check(tmp_path, address)
    assert code == 2 and "RESULT: WE CANNOT TODAY" in text


class Silent:
    """Accepts and never answers."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]


@pytest.mark.parametrize("kind", ["opcua", "mqtt", "siemens", "modbus"])
def test_an_answer_that_never_comes_ends(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(r, "CONNECT_S", 0.5)
    s = Silent()
    try:
        code, text = check(tmp_path, f"127.0.0.1:{s.port}", kind=kind, limit_s=20)
    finally:
        s.sock.close()
    assert code != 0 and "RESULT: WE CAN READ THIS" not in text


def test_the_whole_check_stops_at_the_time_limit(tmp_path, monkeypatch):
    async def hang(*_a):
        await asyncio.sleep(60)

    monkeypatch.setattr(r, "port_answers", hang)
    code, text = check(tmp_path, "192.0.2.10", limit_s=0.2)
    assert code == 2 and "Stopped after" in text
    assert r.LIMIT_S == 60


# ---- security and login -------------------------------------------------------------------------

async def secured_server(tmp_path, *, users=False, refuse_certificate=False):
    from asyncua.crypto.cert_gen import setup_self_signed_certificate
    from asyncua.crypto.permission_rules import User, UserRole
    from cryptography.x509.oid import ExtendedKeyUsageOID

    class Users:
        def get_user(self, iserver, username=None, password=None, certificate=None):
            return User(role=UserRole.User) if (username, password) == ("reader", "pw-synthetic") else None

    async def cert(name, use):
        key, der = tmp_path / f"{name}.pem", tmp_path / f"{name}.der"
        await setup_self_signed_certificate(key, der, f"urn:synthetic:{name}", "localhost", [use], {"countryName": "XX"})
        return str(der), str(key)

    port = free_port()
    srv = Server(user_manager=Users() if users else None)
    await srv.init()
    endpoint = f"opc.tcp://127.0.0.1:{port}/plant/"
    srv.set_endpoint(endpoint)
    if users:
        srv.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        srv.set_identity_tokens([ua.UserNameIdentityToken])
    else:
        sc, sk = await cert("server", ExtendedKeyUsageOID.SERVER_AUTH)
        await srv.load_certificate(sc)
        await srv.load_private_key(sk)
        await srv.set_application_uri("urn:synthetic:server")
        srv.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
    if refuse_certificate:
        from asyncua.common.utils import ServiceError

        async def validator(certificate, app_description):
            raise ServiceError(ua.StatusCodes.BadCertificateUntrusted)

        srv.set_certificate_validator(validator)
    await (await srv.nodes.objects.add_object(2, "Filler")).add_variable(ua.NodeId("Filler.Running", 2), "Running", True)
    await srv.start()
    return srv, endpoint, await cert("client", ExtendedKeyUsageOID.CLIENT_AUTH)


def test_security_needed_and_no_certificate_says_so(loop, tmp_path):
    srv, endpoint, _ = loop.run(secured_server(tmp_path))
    try:
        code, text = check(tmp_path, endpoint)
    finally:
        loop.run(srv.stop())
    assert code == 1 and "Basic256Sha256,SignAndEncrypt" in text and "--certificate" in text


def test_refused_certificate(loop, tmp_path):
    srv, endpoint, (crt, key) = loop.run(secured_server(tmp_path, refuse_certificate=True))
    try:
        code, text = check(tmp_path, endpoint, certificate=crt, private_key=key)
    finally:
        loop.run(srv.stop())
    assert code == 1 and "refused our certificate" in text, text


def test_login_needed_then_wrong_then_right(loop, tmp_path):
    srv, endpoint, _ = loop.run(secured_server(tmp_path, users=True))
    try:
        code, text = check(tmp_path, endpoint)
        assert code == 1 and "A login is needed" in text
        code, text = check(tmp_path, endpoint, user="reader", password="wrong-synthetic")
        assert code == 1 and "refused the login" in text and "wrong-synthetic" not in text
        code, text = check(tmp_path, endpoint, user="reader", password="pw-synthetic")
        assert code == 0 and "pw-synthetic" not in text and "Running = True" in text
    finally:
        loop.run(srv.stop())


def test_the_command_needs_no_config_and_asks_for_the_password(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("getpass.getpass", lambda _p: "typed-synthetic\n")
    assert main(["reach", f"127.0.0.1:{free_port()}", "--kind", "opcua", "--user", "reader"]) == 2
    (saved,) = tmp_path.glob("reach-*.txt")
    assert "typed-synthetic" not in saved.read_text(encoding="utf-8") + capsys.readouterr().out


def test_a_password_typed_into_the_address_is_not_kept(loop, tmp_path):
    plc = loop.run(start_server())
    try:
        _code, text = check(tmp_path, plc.endpoint.replace("//", "//someone:hidden-synthetic@"))
    finally:
        loop.run(plc.server.stop())
    assert "hidden-synthetic" not in text
