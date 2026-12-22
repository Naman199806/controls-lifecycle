"""Brief 320.5: key-shaped literals fail CI before they fail a deploy. Every sample key is built from parts."""
import pytest

import check_key_shapes as k

A = "AbCdEf0123456789xyzQ"


@pytest.mark.parametrize("sample", [
    "sk" + "-" + A, "sk" + "-proj-" + A, "sk" + "_live_" + A, "rk" + "_live_" + A, "rk" + "_live" + A,
    ".".join(["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiJ4In0", "c2lnbmF0dXJl"]),
    ".".join(["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiJ4In0", "SECRETSIGNATURE"]),
])
def test_key_shapes_are_found_and_never_printed(tmp_path, sample):
    (tmp_path / "a.ts").write_text(f'const x = "{sample}";\n', encoding="utf-8")
    out = k.scan(tmp_path, ["a.ts"])
    assert len(out) == 1 and out[0].startswith("a.ts:1:") and sample not in out[0]


@pytest.mark.parametrize("text", [
    "a task-" + "management-and-scheduling page", "risk_live_view_of_the_line", "sk-...", "rk_live...",
    'key = "sk" + "-" + tail',
])
def test_ordinary_words_pass(tmp_path, text):
    (tmp_path / "a.md").write_text(text + "\n", encoding="utf-8")
    assert k.scan(tmp_path, ["a.md"]) == []


def test_binary_and_missing_files_are_skipped(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"\x00" + ("sk" + "-" + A).encode())
    assert k.scan(tmp_path, ["a.bin", "gone.txt"]) == []


def test_build_output_is_scanned_but_not_its_cache(tmp_path):
    for d in ("static", "cache"):
        (tmp_path / ".next" / d).mkdir(parents=True)
        (tmp_path / ".next" / d / "c.js").write_text("sk" + "-" + A, encoding="utf-8")
    out = k.scan(tmp_path, k.walk(tmp_path, ".next"))
    assert len(out) == 1 and "static" in out[0]


def test_repo_is_clean():
    assert k.scan(k.ROOT, k.tracked(k.ROOT)) == []
