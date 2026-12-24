"""``collector connection ...``: what a plant engineer types on the plant PC (brief 334)."""
from __future__ import annotations

import httpx
import pytest

from collector import service
from collector.live.cli import connection_command
from collector.live.settings import ConnectionStore

CID = "0192e0aa-0000-7000-8000-00000000000a"
PASSWORD = "sample pass " + "word 7"


class Reversing:
    def protect(self, data: bytes) -> bytes:
        return data[::-1]

    def unprotect(self, blob: bytes) -> bytes:
        return blob[::-1]


def cloud(req):
    return httpx.Response(200, json={"items": [{"id": CID, "kind": "opcua", "endpoint_label": "Sample PLC",
                                                "line_name": "Line 1", "status": "draft"}], "next_cursor": None})


def run(tmp_path, argv, *, answers=(), secret=PASSWORD, http=cloud):
    args = service._parser().parse_args(["connection", *argv])
    out: list[str] = []
    replies = iter(answers)
    store = ConnectionStore(tmp_path, Reversing())
    code = connection_command(
        args, store, emit=out.append, ask=lambda prompt: next(replies, ""), ask_secret=lambda prompt: secret,
        http=lambda: httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(http)))
    return code, "\n".join(out), store


def test_list_shows_the_web_connections_and_what_they_wait_for(tmp_path):
    code, out, _ = run(tmp_path, ["list"])
    assert code == 0 and CID in out and "Sample PLC" in out and "not set up" in out


def test_set_asks_for_the_address_and_the_password(tmp_path):
    code, out, store = run(tmp_path, ["set", CID], answers=["opc.tcp://plc.example.test:4840", "reader"])
    assert code == 0, out
    assert store.load(CID).source == {"endpoint": "opc.tcp://plc.example.test:4840", "username": "reader"}
    assert store.secret(CID) == PASSWORD and PASSWORD not in out


def test_set_without_prompts(tmp_path):
    code, _, store = run(tmp_path, ["set", CID, "--kind", "mqtt", "--set", "host=broker.example.test",
                                    "--set", "port=1883", "--set", "tls=false", "--set", "topics=plant/#"],
                         secret="")
    assert code == 0
    assert store.load(CID).source == {"host": "broker.example.test", "port": 1883, "tls": False, "topics": ["plant/#"]}


def test_password_replaces_only_the_password(tmp_path):
    run(tmp_path, ["set", CID, "--set", "endpoint=opc.tcp://x:4840", "--set", "username=reader"])
    code, _, store = run(tmp_path, ["password", CID], secret="another one")
    assert code == 0 and store.secret(CID) == "another one" and store.load(CID).source["username"] == "reader"


def test_remove(tmp_path):
    run(tmp_path, ["set", CID, "--set", "endpoint=opc.tcp://x:4840"], secret="")
    code, _, store = run(tmp_path, ["remove", CID])
    assert code == 0 and store.ids() == []


def test_offline_it_needs_the_kind_named(tmp_path):
    def down(req):
        raise httpx.ConnectError("no internet", request=req)

    code, out, store = run(tmp_path, ["set", CID, "--set", "endpoint=opc.tcp://x:4840"], http=down)
    assert code == 2 and "--kind" in out and store.ids() == []


@pytest.mark.parametrize("argv", [["set", CID, "--set", "password=abc"], ["set", CID, "--set", "nonsense"]])
def test_a_secret_on_the_command_line_and_a_bad_setting_are_refused(tmp_path, argv):
    code, out, store = run(tmp_path, argv)
    assert code == 2 and store.ids() == []


def test_live_only_plant_needs_no_folder(tmp_path):
    from collector.config import parse_config

    cfg = parse_config({"api_url": "https://api.example.test", "api_key_env": "K", "folders": []})
    assert cfg.folders == []


def test_selftest_names_a_missing_part():
    from collector.live.selftest import selftest

    out: list[str] = []
    assert selftest(("sqlite3",), out.append) == 0
    assert selftest(("sqlite3", "no_such_driver"), out.append) == 1
    assert any("[MISSING] no_such_driver" in line for line in out)


def test_password_on_an_anonymous_connection_says_so(tmp_path):
    run(tmp_path, ["set", CID, "--set", "endpoint=opc.tcp://x:4840"], secret="")
    code, out, store = run(tmp_path, ["password", CID])
    assert code == 2 and "takes no password" in out and store.secret(CID) is None


def test_without_administrator_rights_it_says_what_to_do(tmp_path, monkeypatch):
    def denied(*a, **kw):
        raise PermissionError("denied")

    monkeypatch.setattr(ConnectionStore, "save", denied)
    code, out, _ = run(tmp_path, ["set", CID, "--set", "endpoint=opc.tcp://x:4840"], secret="")
    assert code == 2 and "administrator" in out


@pytest.mark.parametrize("problem", ["missing", "denied"])
def test_an_export_folder_the_service_cannot_read_does_not_stop_it(tmp_path, monkeypatch, caplog, problem):
    """The service account may not reach a folder (or a share is not up at boot): warn, and go on reading."""
    import threading
    from pathlib import Path

    folder = tmp_path / "exports"
    if problem == "denied":
        folder.mkdir()
        real = Path.is_dir

        def is_dir(self):
            if self == folder:
                raise PermissionError("Access is denied")
            return real(self)

        monkeypatch.setattr(Path, "is_dir", is_dir)
    paths = service.InstallPaths(tmp_path / "program", tmp_path / "data")
    service.first_run(paths, Reversing(), api_url="https://api.example.test", api_key="sample-" + "key",
                      folders=[str(folder)])
    monkeypatch.setattr(service, "_transport", lambda: httpx.MockTransport(lambda r: httpx.Response(404)))
    stop = threading.Event()
    stop.set()
    service.run_service(paths.config_file, paths.key_file, Reversing(), stop)
    assert str(folder) in caplog.text
