"""What the drill's plant PC was doing when it went quiet: thread stacks, asyncio tasks and the runner's own counters.

``install`` hooks two signals on the collector process, so a failed drill can ask before it tears the stack down:
SIGUSR1 writes every thread's stack (faulthandler works even when the interpreter is wedged), SIGUSR2 writes the asyncio
tasks and counters. Both append to ``$CTL/diag.txt``. Nothing here reads or writes a plant system.
"""
from __future__ import annotations

import asyncio
import faulthandler
import io
import logging
import signal
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def uptime() -> float:
    """The kernel's own running time, read from a file, so libfaketime cannot touch it."""
    with open("/proc/uptime") as f:
        return float(f.read().split()[0])


async def witness() -> None:
    """Say so when this process's monotonic clock does not move with the kernel's (brief 333). Every timer in the
    collector runs on it, so a run where the faked clock moves it says nothing about the collector."""
    log = logging.getLogger("harness")
    last = uptime(), time.monotonic()
    while True:
        await asyncio.sleep(0.5)
        now = uptime(), time.monotonic()
        real, seen = now[0] - last[0], now[1] - last[1]
        if abs(seen - real) > 0.5:
            log.warning("CLOCK FAULT: monotonic moved %.1f s while the kernel moved %.1f s", seen, real)
        last = now


def install(path: Path, stats: dict[str, Any]) -> None:
    if not hasattr(signal, "SIGUSR1"):       # Windows
        return
    out = open(path, "a", encoding="utf-8")  # noqa: SIM115 - lives as long as the process
    faulthandler.register(signal.SIGUSR1, file=out, all_threads=True)
    loop = asyncio.get_running_loop()
    install.witness = loop.create_task(witness())            # kept, so the task is not collected

    def tasks() -> None:
        text = io.StringIO()
        for t in asyncio.all_tasks(loop):
            t.print_stack(file=text)
        out.write(f"\n--- wall {datetime.now(timezone.utc).isoformat()} monotonic {time.monotonic():.1f}\n"
                  f"--- runner {stats}\n{text.getvalue()}")
        out.flush()

    loop.add_signal_handler(signal.SIGUSR2, tasks)
