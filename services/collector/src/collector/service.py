"""Installed collector: one `collector.exe` for the CLI, first-run config, doctor and the Windows service.

    collector configure [--if-missing] [--key-only] [--api-url URL --folder DIR ... --api-key-stdin]
    collector doctor    [--config PATH] [--no-network]
    collector run|once  [--config PATH]
    collector service   install | remove | start [--if-configured] | stop | status
    collector pc                              what the heartbeat says about this PC (brief 367)
    collector service-host                    (what the Service Control Manager launches)

Layout (Windows):
    %ProgramFiles%\\ControlsLifecycle\\Collector\\collector.exe      binaries (replaced on update)
    %ProgramData%\\ControlsLifecycle\\Collector\\collector.toml      config, no secrets
    %ProgramData%\\ControlsLifecycle\\Collector\\api_key.dpapi       API key, DPAPI-encrypted
    %ProgramData%\\ControlsLifecycle\\Collector\\state\\               offline queue + audit log

Live connections (brief 334): the service also reads every connection made on the web and set up on this PC
(`collector connection set`): OPC UA, MQTT, SQL, historians, MES and native PLC drivers. Their passwords stay here.

Read-only toward plant systems: the collector only reads, and talks HTTPS to the API. Everything Windows-specific sits behind a small interface
(SecretProtector, ServiceManager) so the logic is tested on Linux with fakes.
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from collector import __version__, tls
from collector.agent import Collector
from collector.client import ApiClient
from collector.config import Config, load_config, parse_config
from collector.doctor import Check, check_folders, check_network
from collector.errors import CollectorConfigError, CollectorError
from collector.fleet_start import api_client, start_fleet
from collector.space import holds_hours, holds_words
from collector.pc_health import PcHealth
from collector.keystore import (API_KEY_ENV, KEY_FILE_MAGIC, DpapiProtector, SecretProtector, check_key,
                                load_api_key, resolve_key, save_api_key)
from collector.live.cli import add_parser as add_connection_parser, connection_command
from collector.live.selftest import selftest
from collector.live.settings import ConnectionStore
from collector.live.supervisor import STOP_WAIT_S as LIVE_STOP_WAIT_S, Supervisor
from collector.reach import add_parser as add_reach_parser, command as reach_command

SERVICE_NAME = "ControlsLifecycleCollector"
SERVICE_DISPLAY = "Controls Lifecycle Collector"
SERVICE_DESCRIPTION = ("Reads controller exports from folders and the live sources set up on this PC, and uploads them to the "
                       "Controls Lifecycle API over outbound HTTPS. Read-only toward plant systems.")
SERVICE_ACCOUNT = rf"NT SERVICE\{SERVICE_NAME}"
REQUIRED_SCOPES = ("ingest:write", "jobs:read")

log = logging.getLogger("collector")


# --- paths --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class InstallPaths:
    program_dir: Path
    data_dir: Path

    @classmethod
    def default(cls, env: Mapping[str, str] | None = None) -> "InstallPaths":
        env = os.environ if env is None else env
        pf = Path(env.get("ProgramFiles") or r"C:\Program Files")
        pd = Path(env.get("ProgramData") or r"C:\ProgramData")
        return cls(pf / "ControlsLifecycle" / "Collector", pd / "ControlsLifecycle" / "Collector")

    @property
    def config_file(self) -> Path:
        return self.data_dir / "collector.toml"

    @property
    def key_file(self) -> Path:
        return self.data_dir / "api_key.dpapi"

    @property
    def state_dir(self) -> Path:
        return self.data_dir / "state"


def config_path(explicit: str | Path | None = None, *, env: Mapping[str, str] | None = None,
                paths: InstallPaths | None = None) -> Path:
    """--config wins, then COLLECTOR_CONFIG, then the ProgramData default."""
    env = os.environ if env is None else env
    if explicit:
        return Path(explicit)
    if env.get("COLLECTOR_CONFIG"):
        return Path(env["COLLECTOR_CONFIG"])
    return (paths or InstallPaths.default(env)).config_file


# --- first-run config ---------------------------------------------------------------------------
def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # a JSON string is a valid TOML basic string


def render_config(paths: InstallPaths, *, api_url: str, folders: Sequence[str],
                  proxy: str | None = None, allow_insecure_http: bool = False) -> str:
    lines = [
        "# Controls Lifecycle collector. Written by `collector configure`.",
        "# The API key is NOT in this file: it is in api_key.dpapi (Windows DPAPI).",
        f"api_url = {_toml_str(api_url.strip().rstrip('/'))}",
        f"api_key_env = {_toml_str(API_KEY_ENV)}",
        "folders = [" + ", ".join(_toml_str(str(f).strip()) for f in folders) + "]",
        f"state_dir = {_toml_str(str(paths.state_dir))}",
        "# Values wait here while the server cannot be reached: at most 2 GB, always leaving 1 GB of the disk free.",
        "# buffer_max_mb = 2048",
        "# buffer_free_floor_mb = 1024",
    ]
    if proxy:
        lines.append(f"proxy = {_toml_str(proxy.strip())}")
    if allow_insecure_http:
        lines.append("allow_insecure_http = true")
    return "\n".join(lines) + "\n"


def write_config(paths: InstallPaths, *, api_url: str, folders: Sequence[str], proxy: str | None = None,
                 allow_insecure_http: bool = False) -> Path:
    import tomllib

    text = render_config(paths, api_url=api_url, folders=folders, proxy=proxy,
                         allow_insecure_http=allow_insecure_http)
    parse_config(tomllib.loads(text), base_dir=paths.data_dir, check_folders=False)  # validate first
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    tmp = paths.config_file.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, paths.config_file)
    return paths.config_file


def first_run(paths: InstallPaths, protector: SecretProtector, *, api_url: str, api_key: str,
              folders: Sequence[str], proxy: str | None = None, allow_insecure_http: bool = False,
              overwrite: bool = False) -> Path:
    """Validate everything, then write config + encrypted key. On any error nothing is written."""
    if paths.config_file.exists() and not overwrite:
        raise CollectorConfigError(f"already configured ({paths.config_file}); use --overwrite or --key-only")
    import tomllib

    folders = [f for f in (str(x).strip() for x in folders) if f]
    text = render_config(paths, api_url=api_url, folders=folders, proxy=proxy,
                         allow_insecure_http=allow_insecure_http)
    parse_config(tomllib.loads(text), base_dir=paths.data_dir, check_folders=False)
    key = check_key(api_key)
    blob_check = protector.protect(b"probe")  # fail before writing if DPAPI is unavailable
    del blob_check
    write_config(paths, api_url=api_url, folders=folders, proxy=proxy, allow_insecure_http=allow_insecure_http)
    save_api_key(paths.key_file, key, protector)
    return paths.config_file


def configure_interactive(paths: InstallPaths, protector: SecretProtector, *,
                          ask: Callable[[str], str] = input,
                          ask_secret: Callable[[str], str] = getpass.getpass,
                          emit: Callable[[str], None] = print, overwrite: bool = False) -> Path:
    emit("Controls Lifecycle collector: first-run setup")
    emit("The collector reads exported files from folders and the live connections you set up. It never writes.")
    while True:
        url = ask("API URL (for example https://api.example.com): ").strip()
        try:
            parse_config({"api_url": url, "api_key_env": API_KEY_ENV, "folders": ["."]}, check_folders=False)
            break
        except CollectorConfigError as e:
            emit("  " + "; ".join(e.details.get("errors", [e.message])))
    while True:
        try:
            key = check_key(ask_secret("API key (input hidden; scopes ingest:write and jobs:read): "))
            break
        except CollectorConfigError as e:
            emit("  " + e.message)
    emit("Folders to watch, one per line (local or \\\\server\\share). Empty line when done; "
         "none at all if this PC only reads live sources.")
    folders: list[str] = []
    while True:
        f = ask(f"  folder {len(folders) + 1}: ").strip().strip('"')
        if not f:
            break
        if not Path(f).is_dir():
            emit(f"  note: {f} is not reachable from this session; doctor will check it again")
        folders.append(f)
    proxy = ask("HTTP proxy (blank for none, e.g. http://proxy.plant.local:8080): ").strip() or None
    path = first_run(paths, protector, api_url=url, api_key=key, folders=folders, proxy=proxy,
                     overwrite=overwrite)
    emit(f"Saved {path} and the encrypted key {paths.key_file}")
    emit(f"While the server cannot be reached, values wait in {paths.state_dir}: at most 2 GB, "
         "always leaving 1 GB of the disk free (buffer_max_mb in the config file).")
    return path


# --- doctor: checks with fixes ------------------------------------------------------------------
@dataclass
class Finding:
    check: Check
    fix: str = ""

    def lines(self) -> list[str]:
        out = [self.check.line()]
        if not self.check.ok and self.fix:
            out.append(f"       fix: {self.fix}")
        return out


def api_http(cfg: Config, key: str, *, transport: httpx.BaseTransport | None = None,
             timeout: float = 15.0) -> httpx.Client:
    return httpx.Client(base_url=cfg.api_url, proxy=cfg.proxy, timeout=timeout, transport=transport, verify=tls.context(),
                        headers={"X-API-Key": key, "User-Agent": f"controls-lifecycle-collector/{__version__}"})


_KEY_FIX = ("create a key in Controls Lifecycle (Settings > API keys) with scopes "
            + " and ".join(REQUIRED_SCOPES) + ", then run `collector configure --key-only`")


def check_scopes(http: httpx.Client) -> list[Finding]:
    """One harmless request per scope the collector needs. Auth runs before anything else on the
    API, so 401 = bad key, 403 = scope missing, anything else = the key got past auth.
    The ingest probe sends an empty body: the API answers 400 and no job can be created."""
    probes = (("jobs:read", "GET", "/jobs/00000000-0000-0000-0000-000000000000"),
              ("ingest:write", "POST", "/jobs/ingest"))
    out: list[Finding] = []
    for scope, method, path in probes:
        name = f"scope {scope}"
        try:
            r = http.request(method, path)
        except httpx.HTTPError as e:
            fix = tls.CERTIFICATE_FIX if "CERTIFICATE_VERIFY_FAILED" in str(e) else (
                "check this PC's internet connection; allow outbound TCP 443 to the API host (or set `proxy`)")
            out.append(Finding(Check(name, False, f"API unreachable: {type(e).__name__}"),
                               fix + "; then rerun `collector doctor`"))
            continue
        if r.status_code == 401:
            out.append(Finding(Check(name, False, "key rejected (HTTP 401): wrong, revoked or for another "
                                                  "environment"), _KEY_FIX))
        elif r.status_code == 403:
            out.append(Finding(Check(name, False, f"key accepted but lacks scope {scope} (HTTP 403)"),
                               _KEY_FIX))
        elif r.status_code >= 500 or r.status_code == 429:
            out.append(Finding(Check(name, False, f"API answered HTTP {r.status_code}"),
                               "the API is busy or down; wait a few minutes and rerun `collector doctor`"))
        else:
            out.append(Finding(Check(name, True, "granted")))
    return out


def _folder_fix(c: Check) -> str:
    target = c.name.split(" ", 1)[1] if " " in c.name else c.name
    if c.name.startswith("state dir"):
        return f'icacls "{target}" /grant "{SERVICE_ACCOUNT}:(OI)(CI)M", or rerun the installer'
    if "read access" in c.detail:
        return f'icacls "{target}" /grant "{SERVICE_ACCOUNT}:(OI)(CI)RX"'
    return (f"check the path is spelled right and reachable from this machine. For a \\\\server\\share, "
            f"grant the computer account (DOMAIN\\{os.environ.get('COMPUTERNAME', 'HOST')}$) Read on "
            "the share. Edit folders with `collector configure --overwrite`")


def _network_fix(c: Check) -> str:
    if c.name.startswith("DNS"):
        return "this machine cannot resolve the API host: check the DNS server, or set `proxy` if the plant uses one"
    if c.name.startswith("proxy"):
        return "the proxy does not answer: check `proxy` host and port with your IT team"
    if "not https" in c.detail:
        return "use an https:// api_url (allow_insecure_http is for lab use only)"
    return ("TLS to the API failed: allow outbound TCP 443 to the API host; if a firewall inspects TLS, "
            "install its root certificate in the Windows certificate store")


def buffer_check(cfg: Config) -> Check:
    """How long an outage the offline buffer lasts (brief 362). Informative: it never fails the doctor."""
    hours = holds_hours(cfg.state_dir, max_bytes=cfg.buffer_max_mb * 1024**2,
                        floor_bytes=cfg.buffer_free_floor_mb * 1024**2)
    return Check("offline buffer", True, f"{holds_words(hours)} (at most {cfg.buffer_max_mb} MB of disk, "
                                         f"leaving {cfg.buffer_free_floor_mb} MB free)")


def doctor(cfg_path: Path, paths: InstallPaths, protector: SecretProtector | None, *,
           env: Mapping[str, str] | None = None, network: bool = True,
           http_factory: Callable[[Config, str], httpx.Client] = api_http,
           network_check: Callable[[Config], list[Check]] = check_network,
           emit: Callable[[str], None] = print) -> int:
    findings: list[Finding] = []
    try:
        cfg = load_config(cfg_path, check_folders=False)
        findings.append(Finding(Check("config", True, str(cfg_path))))
    except CollectorError as e:
        f = Finding(Check("config", False, e.message.splitlines()[0]),
                    "run `collector configure` as an administrator (or fix the file and rerun doctor)")
        for line in f.lines():
            emit(line)
        for err in e.details.get("errors", []):
            emit(f"       - {err}")
        emit("0/1 checks passed")
        return 1

    for c in check_folders(cfg):
        findings.append(Finding(c, "" if c.ok else _folder_fix(c)))
    if network:
        for c in network_check(cfg):
            findings.append(Finding(c, "" if c.ok else _network_fix(c)))
    try:
        key = resolve_key(cfg, _key_file_for(cfg_path, paths), protector, env=env)
        findings.append(Finding(Check("API key", True, "found")))
    except CollectorError as e:
        key = None
        findings.append(Finding(Check("API key", False, e.message), "run `collector configure --key-only` "
                                                                     "as an administrator"))
    findings += connection_findings(_key_file_for(cfg_path, paths).parent, protector)
    findings.append(Finding(buffer_check(cfg)))
    if key:
        http = http_factory(cfg, key)
        try:
            findings += check_scopes(http)
        finally:
            http.close()

    for f in findings:
        for line in f.lines():
            emit(line)
    failed = sum(1 for f in findings if not f.check.ok)
    emit(f"{len(findings) - failed}/{len(findings)} checks passed")
    if failed:
        emit("Note: run doctor as the service account to test its access, e.g. "
             "`psexec -s` for LocalSystem; the service runs as " + SERVICE_ACCOUNT)
    return 1 if failed else 0


# --- Windows service ----------------------------------------------------------------------------
@dataclass(frozen=True)
class ServiceSpec:
    name: str
    display_name: str
    description: str
    exe: Path
    args: str
    account: str
    start: str = "auto"  # auto = starts at boot
    restart_on_failure: bool = True

    @property
    def command_line(self) -> str:
        return f'"{self.exe}" {self.args}'


def service_spec(exe: Path | None = None) -> ServiceSpec:
    exe = Path(exe or sys.executable)
    return ServiceSpec(SERVICE_NAME, SERVICE_DISPLAY, SERVICE_DESCRIPTION, exe, "service-host", SERVICE_ACCOUNT)


class ServiceManager(Protocol):
    def exists(self, name: str) -> bool: ...
    def create(self, spec: ServiceSpec) -> None: ...
    def update(self, spec: ServiceSpec) -> None: ...
    def delete(self, name: str) -> None: ...
    def start(self, name: str) -> None: ...
    def stop(self, name: str) -> None: ...
    def state(self, name: str) -> str: ...


def data_dir_acl_command(data_dir: Path) -> list[str]:
    """Only SYSTEM, Administrators and the service's own SID may touch config, key and queue.
    Inheritance from ProgramData (which lets Users read) is removed."""
    return ["icacls", str(data_dir), "/inheritance:r", "/grant:r",
            "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", f"{SERVICE_ACCOUNT}:(OI)(CI)M"]


def _run_checked(cmd: list[str]) -> None:  # pragma: no cover - Windows only
    subprocess.run(cmd, check=True, capture_output=True)


def install_service(scm: ServiceManager, exe: Path, paths: InstallPaths,
                    run: Callable[[list[str]], None] = _run_checked) -> ServiceSpec:
    """Create (or, on update, re-point) the service, then lock down the data dir. Idempotent."""
    spec = service_spec(exe)
    if scm.exists(spec.name):
        scm.update(spec)
    else:
        scm.create(spec)
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    run(data_dir_acl_command(paths.data_dir))  # after create: the service SID must exist
    return spec


def remove_service(scm: ServiceManager, name: str = SERVICE_NAME) -> None:
    """Stop and delete the service. Config, key and queue are left alone (see purge_data)."""
    if not scm.exists(name):
        return
    if scm.state(name) != "stopped":
        scm.stop(name)
    scm.delete(name)


def is_configured(paths: InstallPaths) -> bool:
    return paths.config_file.is_file() and paths.key_file.is_file()


def start_service(scm: ServiceManager, paths: InstallPaths, *, only_if_configured: bool = False,
                  name: str = SERVICE_NAME) -> bool:
    if only_if_configured and not is_configured(paths):
        return False
    if scm.state(name) != "running":
        scm.start(name)
    return True


def purge_data(paths: InstallPaths) -> None:
    """Delete config, encrypted key, queue and audit log. Only when the admin asks for it."""
    shutil.rmtree(paths.data_dir, ignore_errors=True)


class Pywin32ServiceManager:  # pragma: no cover - Windows only, exercised by the installer workflow
    def __init__(self) -> None:
        import win32service
        import win32serviceutil

        self.ws, self.wsu = win32service, win32serviceutil

    def _scm(self):
        return self.ws.OpenSCManager(None, None, self.ws.SC_MANAGER_ALL_ACCESS)

    def exists(self, name: str) -> bool:
        try:
            self.wsu.QueryServiceStatus(name)
            return True
        except Exception:
            return False

    def _configure(self, h, spec: ServiceSpec) -> None:
        ws = self.ws
        ws.ChangeServiceConfig2(h, ws.SERVICE_CONFIG_DESCRIPTION, spec.description)
        ws.ChangeServiceConfig2(h, ws.SERVICE_CONFIG_DELAYED_AUTO_START_INFO, True)
        if spec.restart_on_failure:
            ws.ChangeServiceConfig2(h, ws.SERVICE_CONFIG_FAILURE_ACTIONS, {
                "ResetPeriod": 86400, "RebootMsg": None, "Command": None,
                "Actions": [(ws.SC_ACTION_RESTART, 60_000)] * 3})

    def create(self, spec: ServiceSpec) -> None:
        ws = self.ws
        scm = self._scm()
        try:
            h = ws.CreateService(scm, spec.name, spec.display_name, ws.SERVICE_ALL_ACCESS,
                                 ws.SERVICE_WIN32_OWN_PROCESS, ws.SERVICE_AUTO_START,
                                 ws.SERVICE_ERROR_NORMAL, spec.command_line, None, 0, None, spec.account, None)
            try:
                self._configure(h, spec)
            finally:
                ws.CloseServiceHandle(h)
        finally:
            ws.CloseServiceHandle(scm)

    def update(self, spec: ServiceSpec) -> None:
        ws = self.ws
        scm = self._scm()
        try:
            h = ws.OpenService(scm, spec.name, ws.SERVICE_ALL_ACCESS)
            try:
                ws.ChangeServiceConfig(h, ws.SERVICE_NO_CHANGE, ws.SERVICE_AUTO_START, ws.SERVICE_NO_CHANGE,
                                       spec.command_line, None, 0, None, spec.account, None, spec.display_name)
                self._configure(h, spec)
            finally:
                ws.CloseServiceHandle(h)
        finally:
            ws.CloseServiceHandle(scm)

    def delete(self, name: str) -> None:
        self.wsu.RemoveService(name)

    def start(self, name: str) -> None:
        self.wsu.StartService(name)
        self.wsu.WaitForServiceStatus(name, self.ws.SERVICE_RUNNING, 30)

    def stop(self, name: str) -> None:
        self.wsu.StopServiceWithDeps(name, waitSecs=30)

    def state(self, name: str) -> str:
        try:
            code = self.wsu.QueryServiceStatus(name)[1]
        except Exception:
            return "not installed"
        return {self.ws.SERVICE_RUNNING: "running", self.ws.SERVICE_STOPPED: "stopped"}.get(code, "pending")


# --- building the running collector -------------------------------------------------------------
def _protector() -> SecretProtector:
    return DpapiProtector()


def _protector_or_none() -> SecretProtector | None:
    try:
        return _protector()
    except CollectorError:
        return None


def _transport() -> httpx.BaseTransport | None:
    return None  # real network; tests swap this


def build(cfg_file: Path, key_file: Path, protector: SecretProtector | None, *,
          folders_must_exist: bool = True) -> Collector:
    cfg = load_config(cfg_file, check_folders=folders_must_exist)
    key = resolve_key(cfg, key_file, protector)
    return Collector(cfg, ApiClient(cfg.api_url, key, proxy=cfg.proxy, transport=_transport()))


LIVE_TIMING: dict[str, float] = {}      # Supervisor timings; empty = its own defaults (tests shorten them)


def start_live(cfg: Config, key: str, data_dir: Path, protector: SecretProtector | None, stop: threading.Event,
               secrets: list[str]) -> Callable[[], None]:
    """The live connections, beside the folders (brief 334). The returned function waits for them to stop."""
    supervisor = Supervisor(ConnectionStore(data_dir, protector), api_url=cfg.api_url, state_dir=cfg.state_dir,
                            http=lambda: api_client(cfg, key, _transport()), secrets_seen=secrets,
                            buffer_max_mb=cfg.buffer_max_mb, buffer_free_floor_mb=cfg.buffer_free_floor_mb,
                            **LIVE_TIMING)
    thread = threading.Thread(target=supervisor.run, args=(stop,), name="live-connections", daemon=True)
    thread.start()
    return lambda: thread.join(LIVE_STOP_WAIT_S)


def run_service(cfg_file: Path, key_file: Path, protector: SecretProtector | None, stop: threading.Event) -> None:
    """What the Windows service does: read the plant until ``stop``, with the fleet agent beside it (brief 331)."""
    # A folder this account cannot read (no grant yet, a share that is not up at boot) must not stop the service and
    # its live connections: say so and carry on; each scan looks again.
    collector = build(cfg_file, key_file, protector, folders_must_exist=False)
    for check in check_folders(collector.cfg):
        if not check.ok:
            log.warning("%s: %s", check.name, check.detail)
    key = resolve_key(collector.cfg, key_file, protector)
    secrets: list[str] = []                                    # connection passwords, to keep out of diagnostics
    health = PcHealth(collector.cfg.state_dir)                 # brief 367: why we started, and that a stop was asked
    health.watch(stop)
    close_fleet = start_fleet(collector.cfg, key, stop, _transport(), secrets=secrets)
    close_live = start_live(collector.cfg, key, key_file.parent, protector, stop, secrets)
    try:
        collector.run_forever(stop)
    except KeyboardInterrupt:                                  # Ctrl+C in a console is a requested stop
        stop.set()
        raise
    except BaseException:
        health.abandon()
        raise
    finally:
        if stop.is_set():
            health.stopped()
        else:
            health.abandon()
        stop.set()
        close_live()
        close_fleet()
        collector.client.close()
        collector.outbox.close()


def connection_findings(data_dir: Path, protector: SecretProtector | None) -> list[Finding]:
    """What this PC has set up for live reading. Nothing is contacted."""
    store = ConnectionStore(data_dir, protector)
    out: list[Finding] = []
    for cid in store.ids():
        name = f"connection {cid}"
        try:
            local = store.load(cid)
            missing = local.missing_secret(store)
        except CollectorError as e:
            out.append(Finding(Check(name, False, e.message), f"collector connection set {cid}"))
            continue
        out.append(Finding(Check(name, not missing, f"waiting for its {missing}" if missing else local.kind),
                           f"collector connection password {cid}" if missing else ""))
    return out


def _key_file_for(cfg_file: Path, paths: InstallPaths) -> Path:
    return paths.key_file if cfg_file == paths.config_file else cfg_file.parent / paths.key_file.name


# pywin32 is Windows-only; importing this module elsewhere must not fail.
try:  # pragma: no cover
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil
except ImportError:  # pragma: no cover
    win32serviceutil = None

if win32serviceutil is not None:  # pragma: no cover - Windows only

    class CollectorService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = SERVICE_DISPLAY
        _svc_description_ = SERVICE_DESCRIPTION

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = threading.Event()
            self.h_stop = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.stop_event.set()
            win32event.SetEvent(self.h_stop)

        SvcShutdown = SvcStop     # Windows shutting down is a requested stop too, not a power cut (brief 367)

        def SvcDoRun(self):
            paths = InstallPaths.default()
            cfg_file = config_path(paths=paths)
            servicemanager.LogInfoMsg(f"{SERVICE_NAME} {__version__} starting, config {cfg_file}")
            try:
                run_service(cfg_file, _key_file_for(cfg_file, paths), _protector_or_none(), self.stop_event)
            except CollectorError as e:
                servicemanager.LogErrorMsg(f"{e.code}: {e.message}. Run `collector doctor` as an administrator.")
                raise


# --- command line -------------------------------------------------------------------------------
def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="collector", description="Controls Lifecycle on-prem collector "
                                 "(reads exported files and live sources, uploads over HTTPS, never writes)")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in (("run", "watch folders and read live connections until stopped"), ("once", "one scan + upload pass, then exit")):
        sub.add_parser(name, help=help_).add_argument("--config", "-c")
    d = sub.add_parser("doctor", help="check config, folders, network, API key and scopes; print fixes")
    d.add_argument("--config", "-c")
    d.add_argument("--no-network", action="store_true", help="skip DNS/TLS checks")
    c = sub.add_parser("configure", help="first-run setup: API URL, API key (DPAPI), folders")
    c.add_argument("--if-missing", action="store_true", help="do nothing if already configured")
    c.add_argument("--key-only", action="store_true", help="replace only the stored API key")
    c.add_argument("--overwrite", action="store_true", help="replace an existing config")
    c.add_argument("--api-url")
    c.add_argument("--folder", action="append", default=[])
    c.add_argument("--proxy")
    c.add_argument("--api-key-stdin", action="store_true", help="read the key from stdin (scripted installs)")
    c.add_argument("--start", action="store_true", help="run doctor, then start the service if it passes")
    s = sub.add_parser("service", help="manage the Windows service")
    s.add_argument("action", choices=("install", "remove", "start", "stop", "status", "purge-data"))
    s.add_argument("--if-configured", action="store_true", help="start only when config and key exist")
    add_connection_parser(sub)
    add_reach_parser(sub)
    sub.add_parser("pc", help="what the heartbeat says about this PC (brief 367)").add_argument("--config", "-c")
    sub.add_parser("selftest", help="check that every live source driver is in this program")
    sub.add_parser("service-host", help=argparse.SUPPRESS)
    return ap


def _configure(args, paths: InstallPaths) -> int:
    if args.if_missing and is_configured(paths):
        print(f"Already configured: {paths.config_file}")
        return 0
    protector = _protector()
    read_key = (lambda _p: sys.stdin.readline()) if args.api_key_stdin else getpass.getpass
    if args.key_only:
        if not paths.config_file.is_file():
            raise CollectorConfigError("not configured yet; run `collector configure` first")
        save_api_key(paths.key_file, read_key("New API key (input hidden): "), protector)
        print(f"Saved the encrypted key {paths.key_file}")
    elif args.api_url or args.folder:
        first_run(paths, protector, api_url=args.api_url or "", api_key=read_key("API key (input hidden): "),
                  folders=args.folder, proxy=args.proxy, overwrite=args.overwrite)
        print(f"Saved {paths.config_file} and the encrypted key {paths.key_file}")
    else:
        configure_interactive(paths, protector, ask_secret=read_key, overwrite=args.overwrite)
    if args.start:
        print("\nRunning doctor...")
        if doctor(paths.config_file, paths, protector) == 0:
            start_service(Pywin32ServiceManager(), paths)
            print(f"Service {SERVICE_NAME} started.")
        else:
            print("Fix the items above, then run `collector doctor` and `collector service start`.")
            if sys.stdin.isatty():
                input("Press Enter to close.")
    return 0


def _service(args, paths: InstallPaths) -> int:  # pragma: no cover - Windows only
    if args.action == "purge-data":
        purge_data(paths)
        return 0
    scm = Pywin32ServiceManager()
    if args.action == "install":
        spec = install_service(scm, Path(sys.executable), paths)
        print(f"Installed {spec.name} ({spec.command_line}) as {spec.account}, starts at boot")
    elif args.action == "remove":
        remove_service(scm)
        print(f"Removed {SERVICE_NAME}. Config kept in {paths.data_dir}")
    elif args.action == "start":
        if not start_service(scm, paths, only_if_configured=args.if_configured):
            print("Not configured yet: run `collector configure`. Service not started.")
    elif args.action == "stop":
        scm.stop(SERVICE_NAME)
    print(f"{SERVICE_NAME}: {scm.state(SERVICE_NAME)}")
    return 0


def _service_host() -> int:  # pragma: no cover - only the Service Control Manager calls this
    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(CollectorService)
    try:
        servicemanager.StartServiceCtrlDispatcher()
    except Exception as e:
        if getattr(e, "winerror", None) == 1063:  # ERROR_FAILED_SERVICE_CONTROLLER_CONNECT
            print("service-host is started by Windows. Use `collector service start`, "
                  "or `collector run` to run in this console.", file=sys.stderr)
            return 2
        raise
    return 0


def _connection(args, paths: InstallPaths) -> int:
    cfg_file = config_path(args.config, paths=paths)
    cfg = load_config(cfg_file, check_folders=False)
    key_file = _key_file_for(cfg_file, paths)
    protector = _protector_or_none()

    def http() -> httpx.Client:
        return api_client(cfg, resolve_key(cfg, key_file, protector), _transport())

    piped = getattr(args, "secret_stdin", False)
    read_secret = (lambda _p: sys.stdin.readline()) if piped else getpass.getpass
    return connection_command(args, ConnectionStore(key_file.parent, protector), http=http, ask_secret=read_secret)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("asyncua").setLevel(logging.WARNING)     # it logs every read at INFO
    paths = InstallPaths.default()
    try:
        if args.cmd == "doctor":
            return doctor(config_path(args.config, paths=paths), paths, _protector_or_none(),
                          network=not args.no_network)
        if args.cmd == "configure":
            return _configure(args, paths)
        if args.cmd == "service":
            return _service(args, paths)
        if args.cmd == "service-host":
            return _service_host()
        if args.cmd == "reach":                                    # no config, key or service (brief 378)
            return reach_command(args, getpass.getpass)
        if args.cmd == "selftest":
            return selftest()
        if args.cmd == "connection":
            return _connection(args, paths)
        cfg_file = config_path(args.config, paths=paths)
        if args.cmd == "pc":
            state = load_config(cfg_file, check_folders=False).state_dir if cfg_file.is_file() else paths.state_dir
            print(json.dumps(PcHealth(state).report(), indent=2))
            return 0
        try:
            collector = build(cfg_file, _key_file_for(cfg_file, paths), _protector_or_none(),
                              folders_must_exist=args.cmd == "once")
        except CollectorError as e:
            print(f"{e.code}: {e.message}", file=sys.stderr)
            print("Run `collector doctor` for fixes.", file=sys.stderr)
            return 2
        try:
            if args.cmd == "once":
                collector.tick()
                print(collector.outbox.counts())
            else:                                              # what the service does, in this console
                stop = threading.Event()
                try:
                    run_service(cfg_file, _key_file_for(cfg_file, paths), _protector_or_none(), stop)
                except KeyboardInterrupt:
                    stop.set()
        finally:
            collector.client.close()
            collector.outbox.close()
        return 0
    except CollectorError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
