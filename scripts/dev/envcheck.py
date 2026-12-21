"""What is missing on this machine for `make dev`? One line per check, with the exact fix.

    python scripts/dev/envcheck.py            # exit 0 only when every required check passes

Standard library only, so it runs before anything is installed. Nothing is changed and no secret value is printed.
Works the same on macOS, Linux and Windows (use WSL 2 for the `make` commands; the checks also run in plain PowerShell).
"""
from __future__ import annotations

import importlib.util
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable

REPO = Path(__file__).resolve().parents[2]

# Import name -> editable install path. `make dev-install` installs exactly these.
PY_PACKAGES: dict[str, str] = {
    "parser": "packages/parser", "rules": "packages/rules", "ai": "packages/ai", "jobqueue": "packages/jobqueue",
    "store": "packages/store", "cad": "packages/cad", "reports": "packages/reports",
    "worker": "services/worker", "api": "services/api", "collector": "services/collector",
    "plantsim": "services/plantsim",
}
EXTRA_IMPORTS = ("httpx", "psycopg", "uvicorn", "asyncua", "pytest")
PORTS = {"web": 3000, "api": 8000, "sign-in stand-in": 9100}


def check(name: str, ok: bool, detail: str = "", fix: str = "", required: bool = True) -> dict:
    return {"name": name, "ok": ok, "detail": detail, "fix": fix, "required": required}


def _version(cmd: list[str]) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        out = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return (out.stdout or out.stderr).strip() or None


def _major(text: str | None) -> int | None:
    m = re.search(r"(\d+)\.(\d+)", text or "")
    return int(m.group(1)) if m else None


def port_free(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def postgres_source(env: dict[str, str] | None = None) -> str | None:
    """How `make dev` gets Postgres: 'url' (DATABASE_URL), 'docker', or None."""
    e = os.environ if env is None else env
    if e.get("DATABASE_URL"):
        return "url"
    if shutil.which("docker"):
        return "docker"
    return None


def run_checks(only_python: bool = False) -> list[dict]:
    out: list[dict] = []
    v = sys.version_info
    out.append(check("python 3.12", v[:2] == (3, 12), f"this is {v.major}.{v.minor}.{v.micro}",
                     "use Python 3.12: `py -3.12 -m venv .venv` on Windows, `python3.12 -m venv .venv` elsewhere, "
                     "then activate it"))
    out.append(check("virtualenv active", sys.prefix != sys.base_prefix, sys.prefix,
                     "create and activate one: `python3.12 -m venv .venv && source .venv/bin/activate` "
                     "(Windows: `.venv\\Scripts\\activate`)", required=False))
    missing = [pkg for pkg in PY_PACKAGES if importlib.util.find_spec(pkg) is None]
    missing += [m for m in EXTRA_IMPORTS if importlib.util.find_spec(m) is None]
    out.append(check("python packages installed", not missing,
                     "all there" if not missing else "missing: " + ", ".join(missing), "run `make dev-install`"))
    if only_python:
        return out

    node = _version(["node", "--version"])
    nmaj = _major(node)
    out.append(check("node 20 or newer", bool(nmaj and nmaj >= 20), node or "node not found",
                     "install Node 22 (https://nodejs.org, or `nvm install 22`)"))
    out.append(check("npm", bool(_version(["npm", "--version"])), "found" if shutil.which("npm") else "npm not found",
                     "npm comes with Node: reinstall Node 22"))
    out.append(check("web dependencies", (REPO / "apps" / "web" / "node_modules").is_dir(),
                     "apps/web/node_modules", "run `make dev-install` (runs `npm ci` in apps/web)"))
    src = postgres_source()
    out.append(check("postgres available", src is not None,
                     {"url": "DATABASE_URL is set", "docker": "docker will start postgres"}.get(src or "", "no DATABASE_URL and no docker"),
                     "start Docker Desktop (or install docker), or point DATABASE_URL at a Postgres 16 database "
                     "you can write to, e.g. postgresql://controls:controls@localhost:5432/controls"))
    if platform.system() == "Windows":
        out.append(check("make", bool(shutil.which("make")), "found" if shutil.which("make") else "make not found",
                         "run the make commands inside WSL 2, or call `python scripts/dev/dev.py up` directly",
                         required=False))
    # Ports: only a hint. A stack of ours that is already running is not an error (dev.py says so itself).
    busy = [f"{n} :{p}" for n, p in PORTS.items() if not port_free(p)]
    out.append(check("ports free", not busy, "free" if not busy else "in use: " + ", ".join(busy),
                     "stop what uses them (is `make dev` already running? try `make dev-down`)", required=False))
    return out


def format_line(c: dict) -> str:
    tag = "PASS" if c["ok"] else ("FAIL" if c["required"] else "WARN")
    line = f"{tag}  {c['name']:<26} {c['detail']}"
    if not c["ok"] and c["fix"]:
        line += f"\n      fix: {c['fix']}"
    return line


def report(checks: Iterable[dict], write: Callable[[str], None] = print) -> bool:
    checks = list(checks)
    for c in checks:
        write(format_line(c))
    bad = [c for c in checks if not c["ok"] and c["required"]]
    write("ready: run `make dev`" if not bad else f"{len(bad)} thing(s) to fix before `make dev`")
    return not bad


def main(argv: list[str] | None = None) -> int:
    return 0 if report(run_checks(only_python="--python" in (argv or sys.argv[1:]))) else 1


if __name__ == "__main__":
    sys.exit(main())
