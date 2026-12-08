"""Command line for the OPC UA collector. Every command is read-only toward the OPC UA server.

    python -m collector.opcua run    --config opcua.toml     collect and upload until Ctrl+C / service stop
    python -m collector.opcua check  --config opcua.toml     connect, read each mapped node once, check the
                                                            user is read-only (exit 2 if it can write)
    python -m collector.opcua browse --config opcua.toml --node "ns=2;s=Line1"   list children (for tag maps)

The API key comes from the env var named by api_key_env (or the DPAPI key file / Credential Manager, as
for the file collector); the OPC UA password from password_env. Neither is ever printed.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Optional

from collector.errors import CollectorError
from collector.opcua.collector import OpcuaCollector
from collector.opcua.config import LiveConfig, load_opcua_config
from collector.opcua.readonly import ReadOnlySession
from collector.opcua.run import _session_factory, load_live_config, run_collector


def _api_key(cfg: LiveConfig, key_file: Optional[Path]) -> str:
    from collector.service import DpapiProtector, resolve_key  # Windows DPAPI when installed

    protector = DpapiProtector() if sys.platform == "win32" else None
    return resolve_key(cfg, key_file or cfg.state_dir.parent / "api_key.dpapi", protector)  # type: ignore[arg-type]


async def _check(cfg: LiveConfig) -> int:
    session = _session_factory(cfg, cfg.opcua.password())()
    await session.connect()
    try:
        names: dict[str, list[str]] = {}
        for t in cfg.opcua.tags:
            names.setdefault(t.node_id, []).append(f"{t.tag} [{t.unit or '-'}]")
        for s in cfg.opcua.states:
            names.setdefault(s.node_id, []).append("state")
            if s.reason_node_id:
                names.setdefault(s.reason_node_id, []).append("reason")
        order = list(names)
        print(f"endpoint: {cfg.opcua.endpoint}  user: {session.user}  mode: {cfg.opcua.mode}")
        bad = 0
        for nid, r in zip(order, await session.read(order)):
            shown = r.value
            for s in cfg.opcua.states:
                if s.node_id == nid and r.good:
                    shown = f"{r.value!r} -> {s.rule.classify(r.value) or 'not in rule table'}"
            print(f"  {nid:<40} {', '.join(names[nid]):<30} {shown if r.good else r.status}")
            bad += 0 if r.good else 1
        writable = await session.check_read_only(order)
        if writable:
            print(f"read-only: FAILED - user {session.user!r} can write {len(writable)} node(s): "
                  f"{', '.join(writable[:5])}. Use a read-only user (docs/integrations/opcua.md).")
            return 2
        print("read-only: OK (the user cannot write any mapped node)")
        return 1 if bad else 0
    finally:
        await session.disconnect()


async def _browse(cfg: LiveConfig, node: str) -> int:
    session = _session_factory(cfg, cfg.opcua.password())()
    await session.connect()
    try:
        for nid, name in await session.browse(node):
            print(f"{nid:<50} {name}")
        return 0
    finally:
        await session.disconnect()


async def _run(cfg: LiveConfig, key: str, alarms=None) -> int:
    from collector.upload import http_client

    stop = asyncio.Event()
    http = http_client(cfg.api_url, key, proxy=cfg.proxy)
    try:
        await run_collector(cfg, http=http, stop=stop, password=cfg.opcua.password(), alarms=alarms)
    except asyncio.CancelledError:
        stop.set()
    finally:
        http.close()
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m collector.opcua", description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=("run", "check", "browse"))
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--node", default="i=85", help="browse: node to list (default: the Objects folder)")
    ap.add_argument("--key-file", type=Path, default=None, help="DPAPI key file (default: next to state_dir)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("asyncua").setLevel(logging.WARNING)
    try:
        cfg, alarms = load_live_config(args.config)
        if args.command == "check":
            return asyncio.run(_check(cfg))
        if args.command == "browse":
            return asyncio.run(_browse(cfg, args.node))
        key = _api_key(cfg, args.key_file)
        return asyncio.run(_run(cfg, key, alarms))
    except CollectorError as e:
        print(f"error [{e.code}]: {e.message}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0


__all__ = ["main", "OpcuaCollector", "ReadOnlySession"]

if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
