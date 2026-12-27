"""python -m collector.mqtt --config mqtt.toml [--check]"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

from collector.errors import CollectorError
from collector.mqtt.collector import MqttCollector
from collector.mqtt.config import load_mqtt_config, subscriptions
from collector.mqtt.upload import HttpLiveUploader
from collector.upload import LiveBuffer


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m collector.mqtt", description=__doc__)
    ap.add_argument("--config", required=True)
    ap.add_argument("--check", action="store_true", help="validate the config and print subscriptions")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        cfg = load_mqtt_config(args.config)
    except CollectorError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        return 2
    if args.check:
        print("Config OK. Subscribes to (read-only):")
        for s in subscriptions(cfg):
            print(f"  {s}")
        return 0
    api_key = os.environ.get(cfg.api_key_env)
    if not api_key:
        print(f"Set the API key in the {cfg.api_key_env} environment variable", file=sys.stderr)
        return 2
    password = os.environ.get(cfg.broker.password_env) if cfg.broker.password_env else None
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    uploader = HttpLiveUploader(cfg.api_url, api_key)
    try:
        buffer = LiveBuffer(Path(args.config).resolve().parent / "mqtt-state" / "live.sqlite3")
        MqttCollector(cfg, uploader, password=password, buffer=buffer).run(stop)
    finally:
        uploader.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
