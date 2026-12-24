"""Why the drills replace the faked clock file instead of writing into it (brief 333). Runs in the chaos-edge image.

A process under libfaketime reads the clock while this one changes the file. Written in place, libfaketime ends the
reader ("failed to parse FAKETIME timestamp"), which is how a drill's collector died. Replaced with ``core.set_clock``,
it must not. Exit 1 when either half stops being true.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import core

FAKETIME = os.environ.get("FAKETIME_LIB", "/usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1")
OFFSETS = ("+600s", "+0", "-3600s")
READER = "import time\nend = time.monotonic() + 4\nwhile time.monotonic() < end: time.time()\n"


def ended(clock: Path, change) -> list[str]:
    """Five readers, each while ``change`` keeps moving the clock. The last words of those that did not survive."""
    env = {**os.environ, "LD_PRELOAD": FAKETIME, "FAKETIME_TIMESTAMP_FILE": str(clock), "FAKETIME_NO_CACHE": "1",
           "FAKETIME_DONT_FAKE_MONOTONIC": "1"}
    words = []
    for _ in range(5):
        core.set_clock(clock, "+0")
        reader = subprocess.Popen([sys.executable, "-c", READER], env=env, stderr=subprocess.PIPE, text=True)
        n = 0
        while reader.poll() is None:
            change(clock, OFFSETS[n % len(OFFSETS)])
            n += 1
            time.sleep(0.0005)
        err = reader.communicate()[1].strip()
        if reader.returncode:
            words.append(err.splitlines()[0] if err else f"exit {reader.returncode}")
    return words


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        clock = Path(d) / "faketime"
        in_place = ended(clock, lambda p, offset: p.write_text(offset + "\n"))
        replaced = ended(clock, core.set_clock)
    print(f"written in place: {len(in_place)} of 5 readers ended {sorted(set(in_place))}")
    print(f"replaced: {len(replaced)} of 5 readers ended {sorted(set(replaced))}")
    return 0 if in_place and not replaced else 1


if __name__ == "__main__":
    sys.exit(main())
