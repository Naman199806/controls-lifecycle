"""Brief 331: how the nightly updater reaches our API. Its key goes to the API and nowhere else, a cut download goes on
where it stopped, a plant's blocked windows hold it back, and a new version that never checks in is rolled back.
SAMPLE data; keys and API keys are made at run time."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector import signing
from collector import updater as up

API = "https://api.example.test"
NOW = datetime(2026, 1, 5, 3, 0, tzinfo=timezone.utc)          # a Monday
KEY = "sample-" + secrets.token_hex(12)
PEM, PUB = signing.generate_key()
BODY = b"MZ new collector 0.2.0 " * 4000
URL = f"{API}/collector/releases/0.2.0/collector.exe"


def offer(body: bytes = BODY) -> dict[str, str]:
    text = json.dumps({"version": "0.2.0", "url": URL, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)})
    return {"manifest": text, "signature": signing.sign_manifest(PEM, text)}


class Cut(httpx.SyncByteStream):
    """A line that drops after ``keep`` bytes."""

    def __init__(self, data: bytes, keep: int) -> None:
        self.data, self.keep = data, keep

    def __iter__(self):
        yield self.data[:self.keep]
        raise httpx.ReadError("the line dropped")


class Server:
    def __init__(self, body: bytes = BODY, cuts: tuple[int, ...] = (), ranges: bool = True) -> None:
        self.body, self.cuts, self.ranges = body, list(cuts), ranges
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        start = 0
        if self.ranges and "range" in request.headers:
            start = int(request.headers["range"].removeprefix("bytes=").rstrip("-"))
        data = self.body[start:]
        headers = {"Content-Length": str(len(data))}
        if start:
            headers["Content-Range"] = f"bytes {start}-{len(self.body) - 1}/{len(self.body)}"
        status = 206 if start else 200
        if self.cuts:
            return httpx.Response(status, headers=headers, stream=Cut(data, self.cuts.pop(0)))
        return httpx.Response(status, headers=headers, content=data)


def host(server, **kw) -> up.WindowsHost:
    return up.WindowsHost(api_url=API, api_key=KEY, transport=httpx.MockTransport(server), **kw)


def test_the_api_key_goes_to_our_api_and_nowhere_else(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=b"{}")

    h = up.WindowsHost(api_url=API, api_key=KEY, transport=httpx.MockTransport(handler))
    for url in (f"{API}/collector/releases/latest", f"{API}:443/x", "https://api.example.test.evil.test/x",
                "https://other.example.test/x", f"{API}:8443/x", "http://api.example.test/x"):
        h.get_json(url)
    assert [r.headers.get("x-api-key") for r in seen] == [KEY, KEY, None, None, None, None]


def test_nothing_offered_is_an_empty_answer():
    assert host(lambda r: httpx.Response(204)).get_json(f"{API}/collector/releases/latest") == {}


def test_a_cut_download_goes_on_where_it_stopped(tmp_path):
    server = Server(cuts=(30_000, 20_000))
    dest = tmp_path / "collector.part"
    host(server).download(URL, dest, len(BODY))
    assert dest.read_bytes() == BODY
    assert [r.headers.get("range") for r in server.seen] == [None, "bytes=30000-", "bytes=50000-"]
    assert all(r.headers["x-api-key"] == KEY for r in server.seen)


def test_a_partial_file_from_yesterday_is_continued_and_a_server_without_range_starts_over(tmp_path):
    dest = tmp_path / "collector.part"
    for ranges in (True, False):
        dest.write_bytes(BODY[:1000])
        server = Server(ranges=ranges)
        host(server).download(URL, dest, len(BODY))
        assert dest.read_bytes() == BODY and server.seen[0].headers["range"] == "bytes=1000-"


def test_a_line_that_delivers_nothing_gives_up_and_keeps_what_it_has(tmp_path):
    dest = tmp_path / "collector.part"
    server = Server(cuts=(500,) + (0,) * 20)
    with pytest.raises(httpx.TransportError):
        host(server).download(URL, dest, len(BODY))
    assert dest.read_bytes() == BODY[:500] and len(server.seen) <= 5


def test_more_bytes_than_signed_are_never_written(tmp_path):
    with pytest.raises(up.UpdateError, match="larger"):
        host(Server(body=BODY + b"extra")).download(URL, tmp_path / "x.part", len(BODY))


# ---- the run -------------------------------------------------------------------------------------------------------

class Pc:
    """A plant PC: the service, the new exe and (optionally) the check-ins the running version writes."""

    def __init__(self, data: Path, server: Server, *, checks_in: tuple[str, ...] = (), local: datetime | None = None,
                 man: dict | None = None) -> None:
        self.data, self.server, self.checks_in, self.man = data, server, checks_in, man if man is not None else offer()
        self.local = local or NOW.replace(tzinfo=None)
        self.state, self.urls, self.version = "running", [], "0.1.0"
        self.net = host(server)

    def get_json(self, url):
        self.urls.append(url)
        return self.man

    def download(self, url, dest, max_bytes):
        self.net.download(url, dest, max_bytes)

    def signature_valid(self, exe):
        return True

    def exe_version(self, exe):
        return "0.2.0"

    def service_state(self):
        return self.state

    def stop_service(self):
        self.state = "stopped"

    def start_service(self):
        self.state = "running"
        exe = self.data.parent / "Program" / "collector.exe"
        self.version = "0.2.0" if exe.read_bytes() == BODY else "0.1.0"

    def sleep(self, seconds):
        if self.state == "running" and self.version in self.checks_in:
            check_in(self.data, self.version, NOW)

    def local_hour(self):
        return 3

    def local_now(self):
        return self.local


def check_in(data: Path, version: str, at: datetime) -> None:
    (data / "state").mkdir(exist_ok=True)
    (data / "state" / "health.json").write_text(json.dumps({"version": version, "at": at.isoformat()}))


@pytest.fixture
def dirs(tmp_path: Path):
    prog, data = tmp_path / "Program", tmp_path / "Data"
    prog.mkdir()
    data.mkdir()
    (prog / "collector.exe").write_bytes(b"MZ old collector 0.1.0")
    (prog / signing.KEY_FILE).write_text(PUB)
    (data / "collector.toml").write_text(f'api_url = "{API}"\nsite = "Sample line 3"\n')
    return prog, data


def run(dirs, pc):
    return up.run_update(dirs[0], dirs[1], pc, current="0.1.0", now=lambda: NOW)


def test_the_updater_asks_for_this_sites_offer(dirs):
    pc = Pc(dirs[1], Server(), man={})
    res = run(dirs, pc)
    assert res.status == "skipped" and res.detail == "no release offered"
    assert pc.urls == [f"{API}/collector/releases/latest?site=Sample+line+3"]


def test_a_download_that_fails_today_is_continued_tomorrow(dirs):
    pc = Pc(dirs[1], Server(cuts=(40_000,) + (0,) * 20))
    res = run(dirs, pc)
    assert res.status == "failed" and res.detail.startswith("download failed")
    pc = Pc(dirs[1], Server())
    res = run(dirs, pc)
    assert res.status == "updated", res.detail
    assert pc.server.seen[0].headers["range"] == "bytes=40000-"
    assert (dirs[0] / "collector.exe").read_bytes() == BODY


def test_a_damaged_partial_file_is_fetched_again_not_blocked_for_good(dirs):
    stage = dirs[0] / "updates" / "0.2.0"
    stage.mkdir(parents=True)
    part = stage / f"collector-{hashlib.sha256(BODY).hexdigest()[:12]}.part"
    part.write_bytes(b"\0" * 1000)                                    # half a download, damaged on this disk
    res = run(dirs, Pc(dirs[1], Server()))
    assert res.status == "failed" and "download it again" in res.detail and not part.exists()
    assert run(dirs, Pc(dirs[1], Server())).status == "updated"


def test_a_tampered_file_is_refused_and_not_tried_again(dirs):
    bad = BODY[:-1] + b"!"
    res = run(dirs, Pc(dirs[1], Server(body=bad)))
    assert res.status == "failed" and "sha256" in res.detail
    assert run(dirs, Pc(dirs[1], Server())).status == "skipped"
    assert (dirs[0] / "collector.exe").read_bytes().endswith(b"0.1.0")


def test_a_blocked_window_holds_the_update(dirs):
    config = dirs[1] / "state" / "remote-config"
    config.mkdir(parents=True)
    (config / "settings.json").write_text(json.dumps({"blocked_windows": [{"start": "02:45", "end": "03:30"}]}))
    pc = Pc(dirs[1], Server())
    res = run(dirs, pc)
    assert res.status == "skipped" and "blocked window 02:45-03:30" in res.detail and pc.server.seen == []
    assert run(dirs, Pc(dirs[1], Server(), local=datetime(2026, 1, 5, 4, 0))).status == "updated"


def test_a_new_version_that_never_checks_in_is_rolled_back(dirs):
    check_in(dirs[1], "0.1.0", NOW - timedelta(seconds=40))           # the old one was talking to us
    pc = Pc(dirs[1], Server(), checks_in=("0.1.0",))
    res = run(dirs, pc)
    assert res.status == "rolled_back" and "never checked in" in res.detail
    assert (dirs[0] / "collector.exe").read_bytes().endswith(b"0.1.0") and pc.state == "running"


def test_a_new_version_that_checks_in_stays(dirs):
    check_in(dirs[1], "0.1.0", NOW - timedelta(seconds=40))
    assert run(dirs, Pc(dirs[1], Server(), checks_in=("0.2.0",))).status == "updated"


def test_with_no_recent_check_in_the_running_service_is_enough(dirs):
    check_in(dirs[1], "0.1.0", NOW - timedelta(hours=2))              # offline, or no fleet agent: as before
    assert run(dirs, Pc(dirs[1], Server())).status == "updated"


def test_the_updater_reads_the_url_key_and_proxy_from_the_collectors_own_files(dirs, monkeypatch):
    (dirs[1] / "collector.toml").write_text(
        f'api_url = "{API}"\napi_key_env = "SAMPLE_KEY_VAR"\nproxy = "http://proxy.example.test:8080"\n')
    monkeypatch.setenv("SAMPLE_KEY_VAR", KEY)
    assert up.transport_settings(dirs[1]) == {"api_url": API, "api_key": KEY,
                                              "proxy": "http://proxy.example.test:8080"}
    monkeypatch.delenv("SAMPLE_KEY_VAR")
    assert up.transport_settings(dirs[1])["api_key"] == ""


def test_the_updater_exe_needs_none_of_the_live_source_libraries(tmp_path):
    """updater.spec leaves them out, so importing one would crash the updater on the plant PC."""
    code = ("import sys, datetime as d\n"
            "from collector import updater as up\n"
            f"up.transport_settings(r'{tmp_path}'); up.latest_url('https://api.example.test', '')\n"
            f"up._blocked_window(r'{tmp_path}', None, 60)\n"
            "print(sorted({m.split('.')[0] for m in sys.modules} & {'paho', 'asyncua', 'google'}))\n")
    src = str(Path(up.__file__).parents[1])
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "PYTHONPATH": src})
    assert r.stdout.strip() == "[]", r.stdout + r.stderr
