import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import envcheck  # noqa: E402


def test_postgres_source_prefers_the_url():
    assert envcheck.postgres_source({"DATABASE_URL": "postgresql://x"}) == "url"


def test_every_failure_says_how_to_fix_it():
    for c in envcheck.run_checks():
        if not c["ok"]:
            assert c["fix"], f"{c['name']} fails without a fix"


def test_report_names_the_fix_and_the_verdict():
    lines: list[str] = []
    ok = envcheck.report([envcheck.check("thing", False, "missing", "install the thing")], lines.append)
    assert not ok
    text = "\n".join(lines)
    assert "FAIL" in text and "fix: install the thing" in text and "1 thing(s) to fix" in text


def test_a_warning_does_not_fail_the_run():
    lines: list[str] = []
    assert envcheck.report([envcheck.check("w", False, "x", "y", required=False)], lines.append)
    assert lines[0].startswith("WARN")


def test_python_package_list_matches_real_folders():
    for pkg, path in envcheck.PY_PACKAGES.items():
        assert (envcheck.REPO / path / "pyproject.toml").is_file(), pkg


def test_ports_are_free_check_handles_a_busy_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        assert not envcheck.port_free(s.getsockname()[1])
