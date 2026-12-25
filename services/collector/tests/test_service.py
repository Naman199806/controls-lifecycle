"""Installer-side logic: first-run config, DPAPI key file (fake protector), doctor with fixes,
Windows service registration (fake service manager). Runs on Linux; nothing touches the network."""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

from collector import service as svc
from collector.config import load_config
from collector.errors import CollectorConfigError

API = "https://api.example.test"
KEY = "rk_live_" + "a" * 32


class FakeProtector:
    """Reversible stand-in for DPAPI: never plain text on disk, but not real crypto."""

    def protect(self, data: bytes) -> bytes:
        return b"FAKE" + bytes(b ^ 0x5A for b in data)

    def unprotect(self, blob: bytes) -> bytes:
        if not blob.startswith(b"FAKE"):
            raise ValueError("not ours")
        return bytes(b ^ 0x5A for b in blob[4:])


@pytest.fixture
def paths(tmp_path: Path) -> svc.InstallPaths:
    return svc.InstallPaths(program_dir=tmp_path / "pf", data_dir=tmp_path / "pd")


@pytest.fixture
def configured(paths, export_dir):
    svc.first_run(paths, FakeProtector(), api_url=API, api_key=KEY, folders=[str(export_dir)])
    return paths


def scope_transport(scopes: set[str] | None, key: str = KEY):
    """Fake API: 401 for an unknown key, 403 when the route's scope is missing, else the route's
    answer to a harmless probe (404 unknown job, 400 empty upload)."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if scopes is None or request.headers.get("x-api-key") != key:
            return httpx.Response(401, json={"detail": "bad key"})
        if request.method == "GET" and request.url.path.startswith("/jobs/"):
            return httpx.Response(404 if "jobs:read" in scopes else 403)
        if request.method == "POST" and request.url.path == "/jobs/ingest":
            return httpx.Response(400 if "ingest:write" in scopes else 403)
        return httpx.Response(500)

    t = httpx.MockTransport(handler)
    t.seen = seen  # type: ignore[attr-defined]
    return t


def http_factory(transport):
    return lambda cfg, key: svc.api_http(cfg, key, transport=transport)


# --- paths --------------------------------------------------------------------------------------
def test_default_paths_use_program_files_and_program_data():
    p = svc.InstallPaths.default({"ProgramFiles": r"C:\PF", "ProgramData": r"C:\PD"})
    assert p.program_dir == Path(r"C:\PF") / "ControlsLifecycle" / "Collector"
    assert p.data_dir == Path(r"C:\PD") / "ControlsLifecycle" / "Collector"
    assert p.config_file.parent == p.data_dir and p.key_file.parent == p.data_dir
    assert p.state_dir == p.data_dir / "state"


def test_config_path_prefers_explicit_then_env(paths):
    assert svc.config_path("x.toml", env={}, paths=paths) == Path("x.toml")
    assert svc.config_path(None, env={"COLLECTOR_CONFIG": "y.toml"}, paths=paths) == Path("y.toml")
    assert svc.config_path(None, env={}, paths=paths) == paths.config_file


# --- DPAPI key file -----------------------------------------------------------------------------
def test_key_file_is_never_plain_text(tmp_path):
    f = tmp_path / "api_key.dpapi"
    svc.save_api_key(f, KEY, FakeProtector())
    raw = f.read_bytes()
    assert KEY.encode() not in raw
    assert raw.startswith(svc.KEY_FILE_MAGIC)
    assert svc.load_api_key(f, FakeProtector()) == KEY


def test_load_missing_key_file_returns_none(tmp_path):
    assert svc.load_api_key(tmp_path / "nope", FakeProtector()) is None


def test_corrupt_or_foreign_key_file_is_a_clear_error(tmp_path):
    f = tmp_path / "api_key.dpapi"
    f.write_bytes(b"hello")
    with pytest.raises(CollectorConfigError, match="not a collector key file"):
        svc.load_api_key(f, FakeProtector())
    f.write_bytes(svc.KEY_FILE_MAGIC + b"garbage")
    with pytest.raises(CollectorConfigError, match="could not be decrypted"):
        svc.load_api_key(f, FakeProtector())


@pytest.mark.parametrize("bad", ["", "   ", "has space", "x" * 600, "line\nbreak"])
def test_bad_keys_are_refused(tmp_path, bad):
    with pytest.raises(CollectorConfigError):
        svc.save_api_key(tmp_path / "k", bad, FakeProtector())


def test_dpapi_protector_refuses_off_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(CollectorConfigError, match="Windows"):
        svc.DpapiProtector()


@pytest.mark.skipif(sys.platform != "win32", reason="real DPAPI only on Windows")
def test_dpapi_round_trip_on_windows():  # pragma: no cover - Windows only
    p = svc.DpapiProtector()
    blob = p.protect(KEY.encode())
    assert KEY.encode() not in blob
    assert p.unprotect(blob) == KEY.encode()


def test_resolve_key_order_env_then_dpapi_file(configured):
    cfg = load_config(configured.config_file)
    assert svc.resolve_key(cfg, configured.key_file, FakeProtector(), env={}) == KEY
    assert svc.resolve_key(cfg, configured.key_file, FakeProtector(),
                           env={cfg.api_key_env: "override"}) == "override"


def test_resolve_key_missing_everywhere_says_how_to_fix(paths, export_dir):
    svc.write_config(paths, api_url=API, folders=[str(export_dir)])
    cfg = load_config(paths.config_file)
    with pytest.raises(CollectorConfigError, match="collector configure"):
        svc.resolve_key(cfg, paths.key_file, FakeProtector(), env={},
                        credential_lookup=lambda t: None)


# --- first-run config ---------------------------------------------------------------------------
def test_first_run_writes_valid_config_and_no_secret(configured, export_dir):
    text = configured.config_file.read_text(encoding="utf-8")
    assert KEY not in text
    cfg = load_config(configured.config_file)
    assert cfg.api_url == API
    assert cfg.folders == [export_dir]
    assert cfg.state_dir == configured.state_dir
    assert configured.key_file.is_file()


def test_first_run_handles_windows_paths_and_quotes(paths, tmp_path):
    weird = tmp_path / "Line 1's exports" / "sub dir"
    weird.mkdir(parents=True)
    unc = r"\\fileserver\plc-exports"
    svc.first_run(paths, FakeProtector(), api_url=API, api_key=KEY, folders=[str(weird), unc],
                  proxy="http://proxy.plant.local:8080")
    cfg = load_config(paths.config_file, check_folders=False)
    assert cfg.folders[0] == weird
    assert "plc-exports" in str(cfg.folders[1])
    assert cfg.proxy == "http://proxy.plant.local:8080"
    import tomllib
    odd = r'D:\a "quoted" \dir'
    assert tomllib.loads(svc.render_config(paths, api_url=API, folders=[odd]))["folders"] == [odd]


def test_first_run_rejects_bad_input_and_writes_nothing(paths, export_dir):
    with pytest.raises(CollectorConfigError, match="https"):
        svc.first_run(paths, FakeProtector(), api_url="ftp://x", api_key=KEY, folders=[str(export_dir)])
    assert not paths.config_file.exists() and not paths.key_file.exists()


def test_first_run_does_not_overwrite_unless_asked(configured, export_dir):
    with pytest.raises(CollectorConfigError, match="already configured"):
        svc.first_run(configured, FakeProtector(), api_url=API, api_key="other", folders=[str(export_dir)])
    svc.first_run(configured, FakeProtector(), api_url=API, api_key="other-key",
                  folders=[str(export_dir)], overwrite=True)
    assert svc.load_api_key(configured.key_file, FakeProtector()) == "other-key"


def test_interactive_configure_prompts_and_hides_key(paths, export_dir):
    answers = iter([API, str(export_dir), "", ""])  # url, folder, blank = done, proxy none
    out = io.StringIO()
    asked_secret = []

    def secret(prompt):
        asked_secret.append(prompt)
        return KEY

    svc.configure_interactive(paths, FakeProtector(), ask=lambda p: next(answers), ask_secret=secret,
                              emit=lambda s: out.write(s + "\n"))
    assert asked_secret and KEY not in out.getvalue()
    assert load_config(paths.config_file).folders == [export_dir]


def test_interactive_configure_reasks_on_bad_url(paths, export_dir):
    answers = iter(["not a url", API, str(export_dir), "", ""])
    out: list[str] = []
    svc.configure_interactive(paths, FakeProtector(), ask=lambda p: next(answers),
                              ask_secret=lambda p: KEY, emit=out.append)
    assert any("https" in line for line in out)
    assert load_config(paths.config_file).api_url == API


# --- doctor -------------------------------------------------------------------------------------
def run_doctor(paths, transport, network=None, protector=None):
    out: list[str] = []
    code = svc.doctor(svc.config_path(None, env={}, paths=paths), paths, protector or FakeProtector(),
                      env={}, http_factory=http_factory(transport),
                      network_check=network or (lambda cfg: []), emit=out.append)
    return code, out


def test_doctor_all_green(configured):
    t = scope_transport({"ingest:write", "jobs:read"})
    code, out = run_doctor(configured, t)
    assert code == 0, out
    assert any("scope ingest:write" in l and "PASS" in l for l in out)
    assert any("scope jobs:read" in l and "PASS" in l for l in out)
    # the ingest probe sends no file, so it can never create a job
    posts = [r for r in t.seen if r.method == "POST"]
    assert posts and all(r.content == b"" for r in posts)


def test_doctor_missing_scope_prints_fix(configured):
    code, out = run_doctor(configured, scope_transport({"jobs:read"}))
    assert code == 1
    text = "\n".join(out)
    assert "[FAIL] scope ingest:write" in text
    assert "fix:" in text and "ingest:write" in text.split("fix:", 1)[1]


def test_doctor_rejected_key_prints_fix(configured):
    code, out = run_doctor(configured, scope_transport(None))
    assert code == 1
    assert any("key rejected" in l for l in out)
    assert any("collector configure --key-only" in l for l in out)


def test_doctor_unreachable_api(configured):
    def boom(request):
        raise httpx.ConnectError("refused")
    code, out = run_doctor(configured, httpx.MockTransport(boom))
    assert code == 1
    assert any("unreachable" in l for l in out)
    assert any("443" in l for l in out if "fix:" in l)


def test_doctor_missing_config_points_to_configure(paths):
    code, out = run_doctor(paths, scope_transport(set()))
    assert code == 1
    assert "collector configure" in "\n".join(out)


def test_doctor_missing_key_points_to_configure(configured):
    configured.key_file.unlink()
    code, out = run_doctor(configured, scope_transport({"ingest:write", "jobs:read"}))
    assert code == 1
    assert any("[FAIL] API key" in l for l in out)
    assert any("--key-only" in l for l in out)


def test_doctor_folder_problem_prints_icacls_fix(configured, export_dir):
    export_dir.rmdir()
    code, out = run_doctor(configured, scope_transport({"ingest:write", "jobs:read"}))
    assert code == 1
    text = "\n".join(out)
    assert f"[FAIL] folder {export_dir}" in text
    assert "fix:" in text


def test_doctor_network_failures_get_fixes(configured):
    from collector.doctor import Check
    net = lambda cfg: [Check("DNS api.example.test", False, "gaierror")]  # noqa: E731
    code, out = run_doctor(configured, scope_transport({"ingest:write", "jobs:read"}), network=net)
    assert code == 1
    assert any("fix:" in l and "DNS" in l for l in out)


def test_doctor_output_never_contains_key(configured):
    _, out = run_doctor(configured, scope_transport({"ingest:write", "jobs:read"}))
    assert KEY not in "\n".join(out)


# --- Windows service registration ---------------------------------------------------------------
class FakeScm:
    def __init__(self):
        self.services: dict[str, dict] = {}
        self.calls: list[tuple] = []

    def exists(self, name):
        return name in self.services

    def create(self, spec):
        self.calls.append(("create", spec.name))
        self.services[spec.name] = {"spec": spec, "state": "stopped"}

    def update(self, spec):
        self.calls.append(("update", spec.name))
        self.services[spec.name]["spec"] = spec

    def delete(self, name):
        self.calls.append(("delete", name))
        del self.services[name]

    def start(self, name):
        self.calls.append(("start", name))
        self.services[name]["state"] = "running"

    def stop(self, name):
        self.calls.append(("stop", name))
        self.services[name]["state"] = "stopped"

    def state(self, name):
        return self.services[name]["state"] if name in self.services else "not installed"


def test_service_spec_starts_at_boot_with_least_privilege():
    spec = svc.service_spec(Path(r"C:\Program Files\ControlsLifecycle\Collector\collector.exe"))
    assert spec.name == "ControlsLifecycleCollector"
    assert spec.start == "auto"
    assert spec.account == r"NT SERVICE\ControlsLifecycleCollector"
    assert spec.command_line == r'"C:\Program Files\ControlsLifecycle\Collector\collector.exe" service-host'
    assert spec.restart_on_failure


def test_install_creates_then_updates(paths):
    scm = FakeScm()
    acl: list[list[str]] = []
    svc.install_service(scm, Path("collector.exe"), paths, run=acl.append)
    svc.install_service(scm, Path("collector.exe"), paths, run=acl.append)
    assert [c[0] for c in scm.calls] == ["create", "update"]
    assert paths.data_dir.is_dir() and paths.state_dir.is_dir()
    assert acl and acl[0][0] == "icacls"


def test_data_dir_acl_locks_out_ordinary_users(paths):
    cmd = svc.data_dir_acl_command(paths.data_dir)
    joined = " ".join(cmd)
    assert "/inheritance:r" in cmd
    assert "*S-1-5-18:(OI)(CI)F" in joined            # SYSTEM
    assert "*S-1-5-32-544:(OI)(CI)F" in joined        # Administrators
    assert r"NT SERVICE\ControlsLifecycleCollector:(OI)(CI)M" in joined
    assert "S-1-5-32-545" not in joined and " Users:" not in joined   # no BUILTIN\Users grant


def test_remove_stops_first_and_keeps_config(configured):
    scm = FakeScm()
    svc.install_service(scm, Path("collector.exe"), configured, run=lambda c: None)
    scm.start("ControlsLifecycleCollector")
    svc.remove_service(scm)
    assert [c[0] for c in scm.calls][-2:] == ["stop", "delete"]
    assert configured.config_file.exists() and configured.key_file.exists()
    svc.remove_service(scm)  # idempotent


def test_start_if_configured(paths, configured):
    scm = FakeScm()
    svc.install_service(scm, Path("collector.exe"), configured, run=lambda c: None)
    assert svc.start_service(scm, configured, only_if_configured=True) is True
    assert scm.state("ControlsLifecycleCollector") == "running"


def test_start_if_configured_skips_fresh_install(tmp_path):
    fresh = svc.InstallPaths(program_dir=tmp_path / "a", data_dir=tmp_path / "b")
    scm = FakeScm()
    svc.install_service(scm, Path("collector.exe"), fresh, run=lambda c: None)
    assert svc.start_service(scm, fresh, only_if_configured=True) is False
    assert scm.state("ControlsLifecycleCollector") == "stopped"


def test_purge_removes_data_only_when_asked(configured):
    svc.purge_data(configured)
    assert not configured.data_dir.exists()


# --- command line -------------------------------------------------------------------------------
def test_cli_configure_from_stdin_then_doctor(paths, export_dir, monkeypatch):
    monkeypatch.setattr(svc, "_protector", lambda: FakeProtector())
    monkeypatch.setattr(svc.InstallPaths, "default", classmethod(lambda cls, env=None: paths))
    monkeypatch.setattr(sys, "stdin", io.StringIO(KEY + "\n"))
    rc = svc.main(["configure", "--api-url", API, "--folder", str(export_dir), "--api-key-stdin"])
    assert rc == 0
    assert KEY not in paths.config_file.read_text(encoding="utf-8")
    # --if-missing on an existing config is a no-op success
    assert svc.main(["configure", "--if-missing"]) == 0


def test_cli_key_only_rotates_key(configured, monkeypatch):
    monkeypatch.setattr(svc, "_protector", lambda: FakeProtector())
    monkeypatch.setattr(svc.InstallPaths, "default", classmethod(lambda cls, env=None: configured))
    before = configured.config_file.read_text(encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("rk_live_new\n"))
    assert svc.main(["configure", "--key-only", "--api-key-stdin"]) == 0
    assert svc.load_api_key(configured.key_file, FakeProtector()) == "rk_live_new"
    assert configured.config_file.read_text(encoding="utf-8") == before


def test_cli_doctor_bad_config_exit_1(tmp_path, capsys):
    assert svc.main(["doctor", "--config", str(tmp_path / "missing.toml"), "--no-network"]) == 1
    assert "collector configure" in capsys.readouterr().out


def test_cli_run_with_bad_config_exit_2(tmp_path, capsys):
    assert svc.main(["once", "--config", str(tmp_path / "missing.toml")]) == 2


def test_cli_once_uploads_with_dpapi_key(configured, sample, monkeypatch):
    monkeypatch.setattr(svc, "_protector", lambda: FakeProtector())
    sent: list[httpx.Request] = []

    def handler(request):
        sent.append(request)
        if request.method == "POST":
            return httpx.Response(202, json={"job_id": "j1", "state": "queued"})
        return httpx.Response(200, json={"job_id": "j1", "state": "queued"})

    monkeypatch.setattr(svc, "_transport", lambda: httpx.MockTransport(handler))
    # stable_seconds=10: first pass sees the file, second (later) pass uploads it
    collector = svc.build(configured.config_file, configured.key_file, FakeProtector())
    collector.tick(now=1000.0)
    collector.tick(now=1100.0)
    collector.client.close()
    collector.outbox.close()
    assert any(r.method == "POST" and r.headers["x-api-key"] == KEY for r in sent)


def test_service_module_has_no_plc_or_write_paths():
    """Read-only toward plant systems: the installer code opens no sockets except the API probe."""
    src = Path(svc.__file__).read_text(encoding="utf-8")
    for forbidden in ("pycomm", "pylogix", "snap7", "opcua", "modbus", "EtherNet/IP"):
        assert forbidden.lower() not in src.lower()


# --- packaging files (static checks; the Windows workflow builds them for real) -----------------
PKG = Path(__file__).resolve().parents[1] / "packaging"


def test_pyinstaller_spec_builds_one_file_exe_from_service_entry():
    spec = (PKG / "collector.spec").read_text(encoding="utf-8")
    assert "onefile=True" in spec or "a.binaries, a.datas" in spec
    assert '"collector"' in spec and "service.py" in spec
    assert "collector-service" not in spec


def test_inno_script_installs_service_and_keeps_config_on_uninstall():
    iss = (PKG / "installer.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=admin" in iss
    assert r"{autopf}\ControlsLifecycle\Collector" in iss
    assert r"{commonappdata}\ControlsLifecycle\Collector" in iss
    assert 'Parameters: "service install"' in iss
    assert 'Parameters: "service remove"' in iss
    assert "/PURGE" in iss and "MB_DEFBUTTON2" in iss       # delete config only when asked, default No
    assert "configure --if-missing" in iss
    # the config dir is never in [Files], so the uninstaller cannot remove it implicitly
    files = iss.split("\n[Files]", 1)[1].split("\n[", 1)[0]
    assert "commonappdata" not in files


def test_workflow_is_weekly_by_hand_or_for_packaging_changes_only():
    """A Windows runner is slow: not on every push (brief 337 replaced "manual only")."""
    wf = (Path(__file__).resolve().parents[3] / ".github" / "workflows" / "collector-installer.yml")
    text = wf.read_text(encoding="utf-8")
    on = text.split("on:", 1)[1].split("\njobs:", 1)[0]
    for trigger in ("workflow_dispatch", "schedule", "pull_request", "push"):
        assert trigger in on
    assert on.count("paths:") == 2                          # both change triggers are limited to the packaging
    assert "windows-latest" in text and "upload-artifact" in text


def test_removing_the_service_removes_the_profile_windows_made_for_its_account(tmp_path):
    """Brief 337: an uninstall left C:\\Windows\\ServiceProfiles\\ControlsLifecycleCollector behind."""
    from collector import service

    folder = tmp_path / "profile"
    (folder / "AppData").mkdir(parents=True)
    waits: list[float] = []
    calls: list[str] = []

    def in_use_twice(sid):
        calls.append(sid)
        if len(calls) < 3:
            raise OSError("the profile is still loaded")

    service.remove_profile("S-1-5-80-1", folder, delete=in_use_twice, sleep=waits.append)
    assert calls == ["S-1-5-80-1"] * 3 and len(waits) == 2 and not folder.exists()

    # Windows does not know it as a profile: the folder still goes, and nothing is raised.
    folder.mkdir()

    def unknown(sid):
        raise OSError("no such profile")

    service.remove_profile("S-1-5-80-1", folder, delete=unknown, sleep=lambda _s: None)
    assert not folder.exists()
    service.remove_profile("S-1-5-80-1", folder, delete=unknown, sleep=waits.append)      # nothing left: no retries
    assert len(waits) == 2
