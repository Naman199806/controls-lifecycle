import os

from collector.scanner import StabilityTracker, iter_candidates, matches, sha256_file


def test_patterns_and_candidates(export_dir):
    (export_dir / "sub").mkdir()
    for n in ("a.L5X", "sub/b.aml", "c.csv", "d.ACD", "e.txt"):
        (export_dir / n).write_text("x")
    found = [p.name for p in iter_candidates([export_dir], ["*.L5X", "*.aml", "*.csv"])]
    assert sorted(found) == ["a.L5X", "b.aml", "c.csv"]
    assert matches("x.L5X", ["*.L5X"]) and not matches("x.ACD", ["*.L5X"])


def test_file_stable_only_after_quiet_period(export_dir):
    f = export_dir / "a.L5X"
    f.write_text("part")
    t = StabilityTracker(10)
    assert t.observe(f, 0) is False          # first sighting
    assert t.observe(f, 5) is False          # unchanged but too soon
    f.write_text("part, more")               # still being written
    os.utime(f, ns=(1, 2_000_000_000))
    assert t.observe(f, 9) is False          # change resets the clock
    assert t.observe(f, 18) is False
    assert t.observe(f, 19) is True          # 10 s quiet since t=9


def test_zero_debounce_needs_two_looks(export_dir):
    f = export_dir / "a.csv"
    f.write_text("x")
    t = StabilityTracker(0)
    assert t.observe(f, 0) is False
    assert t.observe(f, 0) is True


def test_vanished_file_not_stable(export_dir):
    f = export_dir / "a.csv"
    f.write_text("x")
    t = StabilityTracker(0)
    t.observe(f, 0)
    f.unlink()
    assert t.observe(f, 1) is False


def test_sha256(export_dir):
    f = export_dir / "a.csv"
    f.write_bytes(b"abc")
    assert sha256_file(f) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
