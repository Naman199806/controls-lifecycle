"""What the installed service starts beside the reading (brief 331): the fleet agent (check-in, cloud config,
diagnostics, the offered release left for the updater) and the site heartbeat, both outbound HTTPS to our API only.

Each runs in its own thread with its own HTTP client. Nothing here can stop the reading: a start-up error is logged and
the service goes on without it, and a loop that dies is started again after a pause.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Optional

import httpx

from collector import __version__, tls
from collector.config import Config, site_name
from collector.diagnostics import LogTail, collect
from collector.heartbeat import Heartbeat
from collector.updates.agent import RemoteAgent

log = logging.getLogger("collector.fleet")

RESTART_S = 60.0
JOIN_S = 5.0


def api_client(cfg: Config, key: str, transport: Optional[httpx.BaseTransport] = None) -> httpx.Client:
    return httpx.Client(base_url=cfg.api_url, proxy=cfg.proxy, timeout=15.0, transport=transport, verify=tls.context(),
                        headers={"X-API-Key": key, "User-Agent": f"controls-lifecycle-collector/{__version__}"})


def keep_running(name: str, run: Callable[[threading.Event], None], stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            run(stop)
        except Exception as e:  # noqa: BLE001 - the agent must never take the service down
            log.warning("fleet task failed; starting it again", extra={"task": name, "error": type(e).__name__})
            stop.wait(RESTART_S)


def start_fleet(cfg: Config, key: str, stop: threading.Event,
                transport: Optional[httpx.BaseTransport] = None,
                secrets: Optional[list[str]] = None) -> Callable[[], None]:
    """Start both loops; the returned function waits for them and closes their clients, after ``stop`` is set."""
    clients: list[httpx.Client] = []
    threads: list[threading.Thread] = []
    try:
        site = site_name(cfg.site)
        tail = LogTail()
        logging.getLogger("collector").addHandler(tail)
        clients = [api_client(cfg, key, transport), api_client(cfg, key, transport)]
        agent = RemoteAgent(clients[0], site=site, state_dir=cfg.state_dir,
                            diagnostics=lambda: collect(cfg, secrets=[key, *(secrets or [])], log_tail=tail))
        heartbeat = Heartbeat.from_config(cfg, clients[1], site=site)
        for name, run in (("agent", agent.run), ("heartbeat", heartbeat.run)):
            threads.append(threading.Thread(target=keep_running, args=(name, run, stop), name=f"fleet-{name}",
                                            daemon=True))
            threads[-1].start()
    except Exception as e:  # noqa: BLE001 - reading the plant goes on without the agent
        log.error("the fleet agent did not start; reading goes on", extra={"error": type(e).__name__})

    def close() -> None:
        for t in threads:
            t.join(JOIN_S)
        for c in clients:
            c.close()

    return close
