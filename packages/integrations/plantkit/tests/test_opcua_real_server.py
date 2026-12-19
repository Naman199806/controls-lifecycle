"""The kit against a real OPC UA stack: three security modes, three kinds of login, restart, cert rotation, clock skew."""
import asyncio
import datetime as dt

import pytest
from conftest import run
from integrations.plantkit import (
    OpcuaSecurityRejected, OpcuaServerCertChanged, OpcuaTarget, OpcuaUnreachable, ReadOnlyOpcua, WriteRefused,
    estimate_skew_seconds, fingerprint, server_certificate_fingerprint,
)
from rig import PasswordUsers, start_rig


def test_none_browse_and_read():
    async def go():
        rig = await start_rig()
        try:
            async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint)) as k:
                tags = await k.browse()
                paths = {t.path for t in tags}
                assert "Plant/Line1/Filler/State" in paths and "Plant/Line2/Capper/GoodCount" in paths
                assert not any("Server" == p.split("/")[0] for p in paths)          # diagnostics are not machine tags
                got = {s.address: s for s in await k.read([rig.nid("Line1.Filler.State"), rig.nid("Line1.Filler.GoodCount")])}
                assert got[rig.nid("Line1.Filler.State")].value == 1 and got[rig.nid("Line1.Filler.State")].good
                await rig.set("Line1.Filler.GoodCount", 150)
                assert (await k.read([rig.nid("Line1.Filler.GoodCount")]))[0].value == 150
        finally:
            await rig.stop()
    run(go())


@pytest.mark.parametrize("mode", ["Sign", "SignAndEncrypt"])
def test_secured_modes_connect(certs, mode):
    async def go():
        rig = await start_rig(modes=("None", "Sign", "SignAndEncrypt"), cert=certs["server"][:2])
        try:
            t = OpcuaTarget(rig.endpoint, security=mode, client_certificate=certs["client"][0], client_private_key=certs["client"][1])
            async with ReadOnlyOpcua(t) as k:
                assert (await k.read([rig.nid("Line1.Filler.State")]))[0].value == 1
        finally:
            await rig.stop()
    run(go())


def test_encrypted_only_server_refuses_none(certs):
    async def go():
        rig = await start_rig(modes=("SignAndEncrypt",), cert=certs["server"][:2])
        try:
            with pytest.raises((OpcuaSecurityRejected, OpcuaUnreachable)):
                async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint, security="None")):
                    pass
        finally:
            await rig.stop()
    run(go())


def test_username_login_right_and_wrong_password():
    async def go():
        rig = await start_rig(user_manager=PasswordUsers())
        try:
            async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint, username="reader", password="s3cret-read")) as k:
                assert (await k.read([rig.nid("Line1.Filler.State")]))[0].good
            with pytest.raises(OpcuaSecurityRejected) as e:
                async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint, username="reader", password="wrong")):
                    pass
            assert "wrong" not in str(e.value) and "wrong" not in repr(e.value.details)       # never echo a password
        finally:
            await rig.stop()
    run(go())


def test_certificate_login_trusted_and_untrusted(certs):
    from asyncua.crypto.permission_rules import UserRole

    async def go():
        um = _cert_users()
        await um.add_role(certs["client"][0], UserRole.User, "kit")
        rig = await start_rig(modes=("SignAndEncrypt",), cert=certs["server"][:2], user_manager=um)
        try:
            ok = OpcuaTarget(rig.endpoint, security="SignAndEncrypt", client_certificate=certs["client"][0],
                             client_private_key=certs["client"][1], user_certificate=certs["client"][0],
                             user_private_key=certs["client"][1])
            async with ReadOnlyOpcua(ok) as k:
                assert (await k.read([rig.nid("Line1.Filler.State")]))[0].good
            bad = OpcuaTarget(rig.endpoint, security="SignAndEncrypt", client_certificate=certs["client2"][0],
                              client_private_key=certs["client2"][1], user_certificate=certs["client2"][0],
                              user_private_key=certs["client2"][1])
            with pytest.raises(OpcuaSecurityRejected):
                async with ReadOnlyOpcua(bad):
                    pass
        finally:
            await rig.stop()
    run(go())


def _cert_users():
    from asyncua.server.user_managers import CertificateUserManager
    return CertificateUserManager()


def test_server_restart_then_reconnect_on_same_port():
    async def go():
        rig = await start_rig()
        port = rig.port
        k = ReadOnlyOpcua(OpcuaTarget(rig.endpoint, timeout=3))
        await k.connect()
        assert (await k.read([rig.nid("Line1.Filler.State")]))[0].good
        await rig.stop()                                           # the PLC is power-cycled
        with pytest.raises(OpcuaUnreachable):
            await k.read([rig.nid("Line1.Filler.State")])
        with pytest.raises(OpcuaUnreachable):
            await k.reconnect(attempts=2, delay=0.05)               # still down: a clear error, no hang
        rig2 = await start_rig(port=port)                          # and it comes back
        try:
            await k.reconnect(attempts=5, delay=0.1)
            assert (await k.read([rig2.nid("Line1.Filler.State")]))[0].good
        finally:
            await k.disconnect()
            await rig2.stop()
    run(go())


def test_server_certificate_rotation_is_reported_not_trusted(certs):
    async def go():
        rig = await start_rig(modes=("SignAndEncrypt",), cert=certs["server"][:2])
        port = rig.port
        pin = await server_certificate_fingerprint(rig.endpoint)
        assert pin == fingerprint(certs["server"][2])
        t = lambda p: OpcuaTarget(rig.endpoint, security="SignAndEncrypt", client_certificate=certs["client"][0],
                                  client_private_key=certs["client"][1], pinned_server_sha256=p)
        async with ReadOnlyOpcua(t(pin)) as k:
            assert (await k.read([rig.nid("Line1.Filler.State")]))[0].good
        await rig.stop()
        rig2 = await start_rig(port=port, modes=("SignAndEncrypt",), cert=certs["server2"][:2])      # certificate renewed
        try:
            with pytest.raises(OpcuaServerCertChanged) as e:
                await ReadOnlyOpcua(t(pin)).connect()
            assert e.value.details["got"] == fingerprint(certs["server2"][2]) != pin
            with pytest.raises(OpcuaServerCertChanged):
                await ReadOnlyOpcua(t(pin)).reconnect(attempts=3, delay=0.01)      # never retried: needs a person
            new_pin = await server_certificate_fingerprint(rig2.endpoint)           # the person trusts the new one
            async with ReadOnlyOpcua(t(new_pin)) as k:
                assert (await k.read([rig2.nid("Line1.Filler.State")]))[0].good
        finally:
            await rig2.stop()
    run(go())


def test_plc_clock_three_minutes_behind_is_measured():
    async def go():
        rig = await start_rig()
        try:
            behind = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=3)
            await rig.set("Line1.Filler.State", 1, source_ts=behind)
            async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint)) as k:
                skew = estimate_skew_seconds(await k.read([rig.nid("Line1.Filler.State")]))
            assert skew == pytest.approx(-180, abs=5)
        finally:
            await rig.stop()
    run(go())


def test_bad_quality_is_reported_not_stored_as_a_value():
    from asyncua import ua

    async def go():
        rig = await start_rig()
        try:
            await rig.set("Line1.Filler.State", 1, status=ua.StatusCode(ua.StatusCodes.BadSensorFailure))
            async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint)) as k:
                s = (await k.read([rig.nid("Line1.Filler.State")]))[0]
            assert not s.good and s.value is None and "Bad" in s.status
        finally:
            await rig.stop()
    run(go())


def test_preview_collects_values_over_time():
    async def go():
        rig = await start_rig()
        try:
            async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint)) as k:
                a = rig.nid("Line1.Filler.GoodCount")
                task = asyncio.create_task(k.preview([a], seconds=1.2, every=0.3))
                await asyncio.sleep(0.4)
                await rig.set("Line1.Filler.GoodCount", 200)
                out = await task
            vals = [s.value for s in out[a]]
            assert len(vals) >= 3 and vals[0] == 100 and vals[-1] == 200
        finally:
            await rig.stop()
    run(go())


def test_writable_tag_is_flagged_and_nothing_can_write():
    async def go():
        rig = await start_rig()
        try:
            async with ReadOnlyOpcua(OpcuaTarget(rig.endpoint)) as k:
                names = ["Line1.Filler.State", "Line1.Filler.Setpoint"]
                assert await k.writable([rig.nid(n) for n in names]) == [rig.nid("Line1.Filler.Setpoint")]
                with pytest.raises(WriteRefused):
                    k.write_value(rig.nid("Line1.Filler.Setpoint"), 1)
                with pytest.raises(WriteRefused):
                    k.call_method("x")
                assert (await rig.nodes["Line1.Filler.Setpoint"].read_value()) == 50.0     # untouched
        finally:
            await rig.stop()
    run(go())


def test_unreachable_endpoint_is_a_clear_error():
    from rig import free_port
    with pytest.raises(OpcuaUnreachable):
        run(ReadOnlyOpcua(OpcuaTarget(f"opc.tcp://127.0.0.1:{free_port()}/x", timeout=2)).connect())
