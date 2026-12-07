"""Command line: `collector run|once|doctor --config collector.toml`."""
from __future__ import annotations

import argparse
import logging
import sys

from collector.agent import Collector
from collector.client import ApiClient
from collector.config import load_config, resolve_api_key
from collector.doctor import run_doctor
from collector.errors import CollectorError


def build(config_path: str) -> Collector:
    cfg = load_config(config_path)
    client = ApiClient(cfg.api_url, resolve_api_key(cfg), proxy=cfg.proxy)
    return Collector(cfg, client)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="collector", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in (("run", "watch folders until stopped"), ("once", "one scan + upload pass, then exit"),
                        ("doctor", "check config, folders, network and API key")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--config", "-c", default="collector.toml")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.cmd == "doctor":
        return run_doctor(args.config)
    try:
        collector = build(args.config)
    except CollectorError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        for err in e.details.get("errors", []):
            print(f"  - {err}", file=sys.stderr)
        return 2
    try:
        if args.cmd == "once":
            collector.tick()
            print(collector.outbox.counts())
        else:
            try:
                collector.run_forever()
            except KeyboardInterrupt:
                pass
    finally:
        collector.client.close()
        collector.outbox.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
