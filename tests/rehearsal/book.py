"""The rehearsal's record: who did which step, how long it took, how many presses and screens, a picture, and whether it
worked. A step that fails is written down and the run goes on, so one run shows everything that is broken."""
from __future__ import annotations

import json
import re
import time
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass
class Step:
    who: str
    name: str
    ok: bool = True
    seconds: float = 0.0
    clicks: int = 0
    screens: int = 0
    note: str = ""
    error: str = ""
    pictures: list[str] = field(default_factory=list)


class Book:
    def __init__(self, out: Path, say: Callable[[str], None] = print) -> None:
        self.out, self.say = out, say
        self.pictures = out / "pictures"
        self.pictures.mkdir(parents=True, exist_ok=True)
        self.steps: list[Step] = []
        self.now = Step("", "")

    def step(self, who: str, name: str, run: Callable[[], Any], *, page: Any = None,
             instead: Optional[Callable[[], Any]] = None) -> bool:
        """``instead``: what the run does when the step fails, so that the later steps still have what they need."""
        outer, self.now = self.now, Step(who, name)
        step = self.now
        self.say(f"step {len(self.steps) + 1:02d}  {who}: {name}")
        started = time.monotonic()
        try:
            run()
        except Exception as e:                                  # noqa: BLE001 - recorded, and the run is red
            step.ok, step.error = False, f"{type(e).__name__}: {e}"[:1500]
            self.say(f"  FAILED {step.error}")
            self.say(traceback.format_exc(limit=8))
        step.seconds = round(time.monotonic() - started, 1)
        if page is not None:
            self.picture(page, name + ("" if step.ok else " failed"))
        self.steps.append(step)
        if not step.ok and instead is not None:
            try:
                instead()
                step.note = (step.note + " Done another way, so the rest could run.").strip()
            except Exception as e:                              # noqa: BLE001
                step.note = f"Could not be done another way either: {e}"[:500]
        self.now = outer
        return step.ok

    def picture(self, page: Any, name: str) -> None:
        file = f"{len(self.steps) + 1:02d}-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:60]}"
        file = f"{file}-{len(self.now.pictures) + 1}.png" if self.now.pictures else f"{file}.png"
        try:
            page.screenshot(path=str(self.pictures / file), full_page=False)
            self.now.pictures.append(file)
        except Exception as e:                                  # noqa: BLE001 - a missing picture fails nothing
            self.say(f"  no picture: {e}")

    # ---- what a person does, counted ----------------------------------------------------------------
    def click(self, locator: Any) -> None:
        self.now.clicks += 1
        locator.click()

    def choose(self, locator: Any, **option: Any) -> None:
        self.now.clicks += 1
        locator.select_option(**option)

    def files(self, locator: Any, paths: Any) -> None:
        self.now.clicks += 1
        locator.set_input_files(paths)

    def go(self, page: Any, url: str) -> None:
        self.now.screens += 1
        page.goto(url)
        settle(page)

    def to_json(self) -> list[dict[str, Any]]:
        return [asdict(s) for s in self.steps]


def settle(page: Any) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=10_000)
    except Exception:                                           # noqa: BLE001 - a screen that polls is never idle
        pass


def report(out: Path, book: Book, numbers: dict[str, Any], events: list[dict[str, Any]],
           extra: dict[str, Any]) -> tuple[Path, int]:
    """report.json and report.md, and how many things failed."""
    checks = numbers.get("checks", [])
    wrong = [c for c in checks if not c["ok"]]
    failed = [s for s in book.steps if not s.ok]
    (out / "report.json").write_text(json.dumps({"steps": book.to_json(), "numbers": numbers, "plant": events,
                                                 **extra}, indent=1, default=str), encoding="utf-8")
    lines = ["# Pilot rehearsal (SIMULATED plant)", "",
             "This proves the software and the steps against a simulated plant. It does not prove a real plant.", "",
             f"Steps: {len(book.steps)}, failed: {len(failed)}. Numbers checked: {len(checks)}, "
             f"different: {len(wrong)}.", "", "## Steps", "",
             "| Who | Step | Result | Seconds | Clicks | Screens |", "|---|---|---|---|---|---|"]
    lines += [f"| {s.who} | {s.name} | {'ok' if s.ok else 'FAILED'} | {s.seconds} | {s.clicks} | {s.screens} |"
              for s in book.steps]
    if failed:
        lines += ["", "## Failed steps", ""] + [f"- **{s.who}: {s.name}**: {s.error} {s.note}" for s in failed]
    lines += ["", "## Numbers that differ", ""]
    lines += [f"- {c['what']}: the plant {c['the plant']}, the product {c['the product']}" for c in wrong] or ["None."]
    lines += ["", "## Every number", "", "| What | The plant | The product | Same |", "|---|---|---|---|"]
    lines += [f"| {c['what']} | {c['the plant']} | {c['the product']} | {'yes' if c['ok'] else 'NO'} |" for c in checks]
    lines += ["", "## What was done to the plant", ""] + [f"- {e['at_s']} s: {e['what']}" for e in events]
    path = out / "report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path, len(wrong) + len(failed)


__all__ = ["Book", "Step", "report", "settle"]
