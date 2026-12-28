"""Brief 367: what the collector measures about its own PC. Synthetic probes; no real disk or registry is needed."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

from collector import pc_health as pc

GB = 1024**3
T0 = datetime(2026, 12, 20, 2, 0, tzinfo=timezone.utc)


class Pc:
    """A fake plant PC: its clock, disk, uptime, pending update and service setting."""

    def __init__(self):
        self.now, self.free, self.up, self.pending, self.setting = T0, 80 * GB, 3600, False, "delayed"

    def probes(self):
        return pc.Probes(wall=lambda: self.now, free_disk=lambda _p: self.free, uptime_s=lambda: self.up,
                         restart_pending=lambda: (self.pending, self.pending), service_start=lambda: self.setting,
                         memory=lambda: 50_000_000)

    def later(self, hours, *, reboot=False):
        self.now += timedelta(hours=hours)
        self.up = 60 if reboot else self.up + int(hours * 3600)


def health(tmp_path, box, version="1.0.0"):
    return pc.PcHealth(tmp_path, version=version, probes=box.probes())


def whys(h):
    return [s["why"] for s in h.report()["starts"]]


def run(tmp_path, box, *, stop=True, version="1.0.0"):
    h = health(tmp_path, box, version)
    h.started()
    if stop:
        h.stopped()
    return h


def test_first_start_then_a_clean_restart(tmp_path):
    box = Pc()
    run(tmp_path, box)
    box.later(1)
    assert whys(run(tmp_path, box)) == ["first", "restart"]


def test_a_crash_and_a_crash_loop(tmp_path):
    box = Pc()
    run(tmp_path, box, stop=False)
    for _ in range(3):
        box.later(0.02)
        h = run(tmp_path, box, stop=False)
    assert whys(h) == ["first", "crash", "crash", "crash"]


def test_the_pc_went_off_without_shutting_down(tmp_path):
    box = Pc()
    run(tmp_path, box, stop=False)
    box.later(5, reboot=True)
    assert whys(run(tmp_path, box))[-1] == "power"


def test_a_clean_reboot_is_a_restart_and_a_waiting_update_makes_it_an_update(tmp_path):
    box = Pc()
    run(tmp_path, box)
    box.later(24, reboot=True)
    assert whys(run(tmp_path, box))[-1] == "restart"
    box.pending = True
    h = run(tmp_path, box, stop=False)
    h.alive()
    h.stopped()
    box.later(24, reboot=True)
    box.pending = False
    assert whys(run(tmp_path, box))[-1] == "update"


def test_a_new_collector_version_is_an_update(tmp_path):
    box = Pc()
    run(tmp_path, box, stop=False)
    box.later(1)
    assert whys(run(tmp_path, box, version="1.1.0"))[-1] == "update"


def test_starts_older_than_a_week_are_dropped(tmp_path):
    box = Pc()
    run(tmp_path, box)
    box.later(24 * 8)
    assert len(run(tmp_path, box).report()["starts"]) == 1


def test_a_damaged_file_is_not_fatal(tmp_path):
    (tmp_path / "pc-starts.json").write_text("{not json", encoding="utf-8")
    assert whys(run(tmp_path, Pc())) == ["first"]


def test_the_shrink_rate_needs_hours_and_ignores_one_big_copy(tmp_path):
    box = Pc()
    h = health(tmp_path, box)
    assert "disk_shrink_bytes_per_day" not in h.report()
    for hour in range(24):
        box.later(1)
        box.free -= GB // 24
        if hour == 12:
            box.free -= 20 * GB           # someone copied a backup once
        out = h.report()
    assert abs(out["disk_shrink_bytes_per_day"] - GB) < GB * 0.05


def test_freed_space_starts_the_measurement_again(tmp_path):
    box = Pc()
    h = health(tmp_path, box)
    for _ in range(10):
        box.later(1)
        box.free -= GB
        h.report()
    box.free += 30 * GB
    box.later(1)
    assert "disk_shrink_bytes_per_day" not in h.report()


def test_the_report_holds_only_the_listed_facts(tmp_path):
    box = Pc()
    out = run(tmp_path, box).report()
    assert set(out) <= set(pc.FIELDS)
    assert out["service_start"] == "delayed" and out["restart_pending"] is False and out["memory_bytes"] == 50_000_000
    assert set(out["starts"][0]) == {"at", "why"}
    json.dumps(out)


def test_what_cannot_be_measured_is_left_out(tmp_path):
    box = Pc()
    probes = box.probes()
    probes = pc.Probes(wall=probes.wall, free_disk=lambda _p: None, uptime_s=lambda: None,
                       restart_pending=lambda: (None, None), service_start=lambda: None, memory=lambda: None)
    out = pc.PcHealth(tmp_path, version="1", probes=probes).report()
    assert set(out) == {"utc_offset_min"}          # no starts either: nothing was ever recorded


def test_the_real_probes_answer_without_raising(tmp_path):
    out = pc.PcHealth(tmp_path, version="1").report()
    assert out["disk_free_bytes"] > 0


def test_the_service_marks_a_requested_stop_as_clean_and_a_crash_not(tmp_path):
    box = Pc()
    stop = threading.Event()
    h = health(tmp_path, box)
    waiter = h.watch(stop)
    stop.set()
    waiter.join(5)
    assert whys(run(tmp_path, box))[-1] == "restart"
    stop2 = threading.Event()
    h = health(tmp_path, box)
    waiter = h.watch(stop2)
    h.abandon()
    stop2.set()
    waiter.join(5)
    assert whys(run(tmp_path, box))[-1] == "crash"
