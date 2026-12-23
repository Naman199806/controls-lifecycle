"""What the drill's plant PC was doing when it went quiet: thread stacks, asyncio tasks and the runner's own counters.

``install`` hooks two signals on the collector process, so a failed drill can ask before it tears the stack down:
SIGUSR1 writes every thread's stack (faulthandler works even when the interpreter is wedged), SIGUSR2 writes the asyncio
tasks and counters. Both append to ``$CTL/diag.txt``. Nothing here reads or writes a plant system.
"""
from __future__ import annotations

import asyncio
import faulthandler
import io
import signal
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def install(path: Path, stats: dict[str, Any]) -> None:
    if not hasattr(signal, "SIGUSR1"):       # Windows
        return
    out = open(path, "a", encoding="utf-8")  # noqa: SIM115 - lives as long as the process
    faulthandler.register(signal.SIGUSR1, file=out, all_threads=True)
    loop = asyncio.get_running_loop()

    def tasks() -> None:
        text = io.StringIO()
        for t in asyncio.all_tasks(loop):
            t.print_stack(file=text)
        out.write(f"\n--- wall {datetime.now(timezone.utc).isoformat()} monotonic {time.monotonic():.1f}\n"
                  f"--- runner {stats}\n{text.getvalue()}")
        out.flush()

    loop.add_signal_handler(signal.SIGUSR2, tasks)
