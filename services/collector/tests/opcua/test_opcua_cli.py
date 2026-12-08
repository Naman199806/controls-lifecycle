"""`python -m collector.opcua check|browse`: the commissioning tools. Read-only, like the collector."""
from __future__ import annotations

import asyncio
import threading

import pytest

pytest.importorskip("asyncua")

from collector.opcua.__main__ import main  # noqa: E402
from opcua_testserver import running_server  # noqa: E402

M1 = "0190d0a8-6a1e-7c2b-9a3e-000000000001"


class Plc:
    """Run the in-process server on its own loop thread so the CLI can use asyncio.run itself."""

    def __init__(self, writable: str | None = None):
        self.ready = threading.Event()
        self.stop = None
        self.writable = writable
        self.t = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)

    async def _main(self):
        async with running_server() as plc:
            if self.writable:
                await plc.make_writable(self.writable)
            self.plc = plc
            self.stop = asyncio.Event()
            self.loop = asyncio.get_running_loop()
            self.ready.set()
            await self.stop.wait()

    def __enter__(self):
        self.t.start()
        assert self.ready.wait(20)
        return self.plc

    def __exit__(self, *exc):
        self.loop.call_soon_threadsafe(self.stop.set)
        self.t.join(20)


def write_cfg(tmp_path, plc):
    p = tmp_path / "opcua.toml"
    p.write_text(f"""
api_url = "https://api.example.test"
api_key_env = "COLLECTOR_API_KEY"
state_dir = "{(tmp_path / 'state').as_posix()}"

[opcua]
endpoint = "{plc.endpoint}"

[[opcua.tags]]
node_id = "{plc.node_id('FillWeight')}"
machine_id = "{M1}"
tag = "Fill weight"
unit = "g"

[[opcua.states]]
node_id = "{plc.node_id('State')}"
machine_id = "{M1}"
running = [1]
stopped = [0]
""", encoding="utf-8")
    return p


def test_check_reads_every_node_and_confirms_read_only(tmp_path, capsys):
    with Plc() as plc:
        code = main(["check", "--config", str(write_cfg(tmp_path, plc))])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Fill weight" in out and "500.0" in out and "running" in out
    assert "read-only: OK" in out and "anonymous" in out


def test_check_fails_when_the_user_can_write(tmp_path, capsys):
    with Plc(writable="State") as plc:
        code = main(["check", "--config", str(write_cfg(tmp_path, plc))])
    out = capsys.readouterr().out
    assert code == 2 and "can write" in out


def test_browse_lists_children(tmp_path, capsys):
    with Plc() as plc:
        code = main(["browse", "--config", str(write_cfg(tmp_path, plc)), "--node", "i=85"])
    out = capsys.readouterr().out
    assert code == 0 and "Filler3" in out


def test_bad_config_is_reported_not_raised(tmp_path, capsys):
    p = tmp_path / "bad.toml"
    p.write_text('api_url = "https://x"\n', encoding="utf-8")
    assert main(["check", "--config", str(p)]) == 2
    assert "Invalid OPC UA collector config" in capsys.readouterr().err


def test_run_needs_the_api_key(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("COLLECTOR_API_KEY", raising=False)
    with Plc() as plc:
        code = main(["run", "--config", str(write_cfg(tmp_path, plc))])
    assert code == 2 and "COLLECTOR_API_KEY" in capsys.readouterr().err
