"""``python -m collector.updates <command>``

    agent  --config collector.toml --site "Plant 1 / Line 3"    check in every 60 s (runs with the service)
    apply  [--data-dir DIR] [--program-dir DIR]                 install a waiting release (scheduled task, as admin)
    keygen --out DIR            sign --key release.pem manifest.json       Racklore's release tooling
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
from pathlib import Path

from collector.errors import CollectorError
from collector.updater import load_policy, read_api_url, transport_settings
from collector.updates import manifest
from collector.updates.installer import run_apply


def _agent(a: argparse.Namespace) -> int:
    from collector.config import load_config
    from collector.diagnostics import LogTail, collect
    from collector.service import InstallPaths, _key_file_for, _protector_or_none, api_http, resolve_key
    from collector.updates.agent import RemoteAgent

    paths = InstallPaths.default()
    cfg_file = Path(a.config) if a.config else paths.config_file
    cfg = load_config(cfg_file, check_folders=False)
    key = resolve_key(cfg, _key_file_for(cfg_file, paths), _protector_or_none())
    tail = LogTail()
    logging.getLogger("collector").addHandler(tail)
    http = api_http(cfg, key)
    agent = RemoteAgent(http, site=a.site, state_dir=cfg.state_dir,
                        diagnostics=lambda: collect(cfg, secrets=[key], log_tail=tail))
    try:
        if a.once:
            return 0 if agent.run_once() else 1
        agent.run(threading.Event())
    except KeyboardInterrupt:
        pass
    finally:
        http.close()
    return 0


def _apply(a: argparse.Namespace) -> int:
    from collector.updates.winhost import WindowsFleetHost

    policy = load_policy(a.data_dir, a.program_dir)
    if not policy.enabled:
        print("idle: auto-update is switched off in updater.toml")
        return 0
    res = run_apply(a.program_dir, a.data_dir, WindowsFleetHost(**transport_settings(a.data_dir)),
                    api_url=read_api_url(a.data_dir),
                    require_authenticode=policy.require_authenticode)
    print(f"{res.status}: {res.detail}")
    return 1 if res.status in ("failed", "rolled_back") else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="collector.updates")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("agent")
    g.add_argument("--config")
    g.add_argument("--site", required=True)
    g.add_argument("--once", action="store_true")
    u = sub.add_parser("apply")
    pf, pd = os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramData", r"C:\ProgramData")
    u.add_argument("--program-dir", type=Path, default=Path(pf) / "ControlsLifecycle" / "Collector")
    u.add_argument("--data-dir", type=Path, default=Path(pd) / "ControlsLifecycle" / "Collector")
    k = sub.add_parser("keygen")
    k.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("sign")
    s.add_argument("--key", type=Path, required=True)
    s.add_argument("manifest", type=Path)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        if a.cmd == "agent":
            return _agent(a)
        if a.cmd == "apply":
            return _apply(a)
        if a.cmd == "keygen":
            pem, pub = manifest.generate_key()
            a.out.mkdir(parents=True, exist_ok=True)
            with (a.out / "release.pem").open("xb") as f:      # never overwrite a release key
                f.write(pem)
            (a.out / manifest.KEY_FILE).write_text(pub + "\n", encoding="utf-8")
            print(f"Wrote {a.out / 'release.pem'} (keep offline) and {a.out / manifest.KEY_FILE}")
            return 0
        text = a.manifest.read_text(encoding="utf-8")
        print(json.dumps({"manifest": text, "signature": manifest.sign_manifest(a.key.read_bytes(), text)}))
        return 0
    except CollectorError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
