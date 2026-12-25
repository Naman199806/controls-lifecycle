"""python -m collector.mapping {test,run} --config line1.toml

    test   connect with the read-only login, browse, report the result to the wizard, print a summary, exit
    run    collect and forward until Ctrl+C / service stop (store-and-forward on disk)

The API key is read from the environment variable named by api_key_env; it is never printed or logged.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import signal
import sys

import httpx

from collector import __version__, tls
from collector.errors import CollectorError
from collector.mapping.config import load_connection_config, make_source
from collector.mapping.runner import run_connection
from collector.mapping.uplink import Uplink


def _http(cfg) -> httpx.Client:
    key = os.environ.get(cfg.api_key_env)
    if not key:
        raise SystemExit(f"environment variable {cfg.api_key_env} (the collector API key) is not set")
    return httpx.Client(base_url=cfg.api_url, headers={"X-API-Key": key, "User-Agent": f"collector/{__version__}"},
                        timeout=30.0, verify=tls.context())


async def _test(cfg) -> int:
    src = make_source(cfg)
    up = Uplink(_http(cfg), cfg.connection_id)
    try:
        await src.connect()
        nodes = await src.browse()
    except Exception as e:  # noqa: BLE001 - report any failure to the wizard and the console
        up.send_browse([], ok=False, error=f"{type(e).__name__}: {e}"[:500])
        print(f"connection test FAILED: {type(e).__name__}: {e}")
        return 1
    finally:
        try:
            await src.close()
        except Exception:  # noqa: BLE001
            pass
    up.send_browse(nodes, ok=True)
    print(f"connection test OK: {len(nodes)} tags / topics / columns browsed and sent to the wizard")
    return 0


async def _run(cfg) -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):           # Windows: Ctrl+C raises KeyboardInterrupt instead
            pass
    try:
        await run_connection(cfg, source=make_source(cfg), http=_http(cfg), stop=stop)
    except KeyboardInterrupt:
        stop.set()
    return 0


async def _watch(cfg, map_path: str, minutes: float, out: str | None) -> int:
    """Read the candidates in a draft signal map for `minutes` and say which ones the live values support."""
    import json

    from collector.mapping.signal_map import load_signal_map
    from collector.mapping.watch import report, watch_and_check

    sm = load_signal_map(map_path)
    src = make_source(cfg)
    await src.connect()
    try:
        checks = await watch_and_check(src, sm, minutes=minutes, period_ms=cfg.period_ms)
    finally:
        await src.close()
    rep = report(checks)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2)
    for machine, m in rep.items():
        print(f"{machine}: {m['status']}")
        for role, r in m["roles"].items():
            print(f"  {role}: {r['status']}" + "".join(f"\n    - {x}" for x in r["reasons"]))
    return 0 if all(m["status"] == "confirmed" for m in rep.values()) else 3


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m collector.mapping")
    p.add_argument("command", choices=["test", "run", "watch"])
    p.add_argument("--config", required=True)
    p.add_argument("--map", help="watch: the draft signal map (TOML) to check")
    p.add_argument("--minutes", type=float, default=10.0, help="watch: how long to watch (default 10)")
    p.add_argument("--out", help="watch: write the JSON report here")
    a = p.parse_args(argv)
    try:
        cfg = load_connection_config(a.config)
        if a.command == "watch":
            if not a.map:
                p.error("watch needs --map")
            return asyncio.run(_watch(cfg, a.map, a.minutes, a.out))
        return asyncio.run(_test(cfg) if a.command == "test" else _run(cfg))
    except CollectorError as e:
        print(f"{e.code}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
