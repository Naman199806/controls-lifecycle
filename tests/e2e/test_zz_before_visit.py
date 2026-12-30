"""Brief 378 end to end: the person in the shop runs `collector reach` against the simulated plant PLC, with no config,
no key and no API, and gets one small file to send. Synthetic data only."""
import asyncio
import threading

from plantsim.servers.opcua import OpcuaPlc

from collector.service import main


def test_reach_the_simulated_plant_and_save_the_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()

    def run(coro):
        return asyncio.run_coroutine_threadsafe(coro, loop).result(30)

    plc = OpcuaPlc()
    run(plc.start())
    try:
        code = main(["reach", plc.endpoint, "--out", "reach.txt"])
    finally:
        run(plc.stop())
        loop.call_soon_threadsafe(loop.stop)

    text = (tmp_path / "reach.txt").read_text(encoding="utf-8")
    assert code == 0, text
    assert "RESULT: WE CAN READ THIS" in text
    assert "Filler3/State" in text and "(looks like a machine state)" in text
    assert "Filler3/GoodCount" in text and "(looks like a part counter)" in text
    assert plc.write_attempts == []
    assert list(tmp_path.iterdir()) == [tmp_path / "reach.txt"]          # one file, and nothing else left behind
    assert "Saved" in capsys.readouterr().out
