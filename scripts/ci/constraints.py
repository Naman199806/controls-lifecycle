#!/usr/bin/env python3
"""One constraints file, exact versions, every CI install and image (brief 320).

    python scripts/ci/constraints.py check            # CI: nothing installs without the file, nothing is unpinned
    python scripts/ci/constraints.py lock             # after adding a dependency (needs `pip install uv`)
    python scripts/ci/constraints.py lock --upgrade   # newest versions that the pyproject ranges allow
"""
from __future__ import annotations

import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FILE = "constraints.txt"
SKIP_DIRS = {"node_modules", ".venv", ".git", ".next"}
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*")
COMMAND = re.compile(r"^\s*(?:RUN\s+|then\s+)?(?:\S*python3?\s+-m\s+)?pip3?\s+install\b(.*)")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _find(root: Path, pattern: str) -> list[Path]:
    return sorted(p for p in root.rglob(pattern) if not SKIP_DIRS & set(p.relative_to(root).parts))


def pins(path: Path) -> dict[str, list[str]]:
    """{package: [versions]} (more than one when the version differs by platform)."""
    out: dict[str, list[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            m = re.match(r"^([A-Za-z0-9._-]+)(\[[^\]]*\])?==([^\s;]+)\s*(;.*)?$", line)
            if not m:
                raise ValueError(f"{path.name}: not an exact pin: {line}")
            out.setdefault(_norm(m[1]), []).append(m[3])
    return out


def requirements(root: Path) -> tuple[dict[str, set[str]], set[str]]:
    """({external requirement string: files that ask for it}, names of our own packages)."""
    projects = {p: tomllib.loads(p.read_text(encoding="utf-8")).get("project", {}) for p in _find(root, "pyproject.toml")}
    local = {_norm(v["name"]) for v in projects.values() if "name" in v}
    wanted: list[tuple[str, Path]] = []
    for path, project in projects.items():
        for req in [*project.get("dependencies", []),
                    *(r for group in project.get("optional-dependencies", {}).values() for r in group)]:
            wanted.append((req, path))
    for path in [*_find(root, "requirements*.txt"), *_find(root, "tools.in")]:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line and not line.startswith("-"):
                wanted.append((line, path))
    out: dict[str, set[str]] = {}
    for req, path in wanted:
        m = NAME.match(req)
        if m and _norm(m[0]) not in local:
            out.setdefault(req, set()).add(path.relative_to(root).as_posix())
    return out, local


def installed_names(command: str) -> list[str]:
    """Package names given by name to ``pip install`` in a shell command (paths and our folders are not names)."""
    names = []
    for line in command.replace("\\\n", " ").splitlines():
        for part in re.split(r"&&|\|\||;|\|", line):
            m = COMMAND.match(part)                      # only a command, not words in a message
            if not m:
                continue
            try:
                words = shlex.split(m[1], comments=True)
            except ValueError:
                words = m[1].split()
            skip = False
            for w in words:
                if skip or w.startswith("-"):
                    skip = w in ("-r", "-c", "-e")
                    continue
                if w.startswith((".", "$", ">")) or "/" in w or not NAME.match(w):
                    continue
                names.append(_norm(NAME.match(w)[0]))
    return names


def _workflows(root: Path, known: set[str]) -> list[str]:
    bad = []
    for path in _find(root / ".github" / "workflows", "*.yml"):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for job, spec in (doc.get("jobs") or {}).items():
            has = "PIP_CONSTRAINT" in {**(doc.get("env") or {}), **(spec.get("env") or {})}
            for step in spec.get("steps") or []:
                run = str(step.get("run", ""))
                for name in installed_names(run):
                    if name not in known:
                        bad.append(f"{path.name}: job {job}: {name} is not pinned in {FILE}")
                if not has and re.search(r"\bpip3? install\b|make dev", run + str(step.get("with", ""))):
                    bad.append(f"{path.name}: job {job}: installs before PIP_CONSTRAINT is set")
                    break
                has = has or "PIP_CONSTRAINT=" in run
    return bad


def _images(root: Path, known: set[str]) -> list[str]:
    bad = []
    for path in _find(root, "Dockerfile*"):
        if path.name.endswith(".dockerignore"):
            continue
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8").replace("\\\n", " ")
        for stage in re.split(r"(?m)^(?=FROM )", text):
            if not re.search(r"(?m)^RUN .*\bpip install\b", stage):
                continue
            if f"COPY {FILE}" not in stage or "PIP_CONSTRAINT" not in stage.split("pip install")[0]:
                bad.append(f"{rel}: pip install without {FILE}")
            bad += [f"{rel}: {n} is not pinned in {FILE}" for n in installed_names(stage) if n not in known]
            ignore = path.with_name(path.name + ".dockerignore")
            if ignore.exists() and f"!{FILE}" not in ignore.read_text(encoding="utf-8").splitlines():
                bad.append(f"{rel}: {ignore.name} leaves {FILE} out of the build context")
    return bad


def check(root: Path = ROOT) -> list[str]:
    try:
        pinned = pins(root / FILE)
    except (OSError, ValueError) as e:
        return [str(e)]
    wanted, local = requirements(root)
    bad = [f"{', '.join(sorted(where))}: {req} is not pinned in {FILE}"
           for req, where in wanted.items() if _norm(NAME.match(req)[0]) not in pinned]
    known = set(pinned) | local | {"pip"}
    return bad + _workflows(root, known) + _images(root, known)


def lock(root: Path = ROOT, *, upgrade: bool = False) -> int:
    wanted = "\n".join(sorted(requirements(root)[0])) + "\n"
    return subprocess.run([sys.executable, "-m", "uv", "pip", "compile", "-", "--universal", "--python-version", "3.12",
                           "--no-annotate", "--no-header", "--quiet", "-o", FILE, *(["--upgrade"] if upgrade else [])],
                          input=wanted, text=True, cwd=root).returncode


HEADER = """# Exact versions for every CI install and Docker image (brief 320). Do not edit by hand:
#   pip install uv && python scripts/ci/constraints.py lock      (after a new dependency)
# Newer versions are tried weekly by .github/workflows/dependency-refresh.yml.
"""


def main(argv: list[str]) -> int:
    if argv[:1] == ["lock"]:
        code = lock(upgrade="--upgrade" in argv)
        if not code:
            body = (ROOT / FILE).read_text(encoding="utf-8")
            (ROOT / FILE).write_text(HEADER + body.replace(HEADER, ""), encoding="utf-8", newline="\n")
        return code
    bad = check(ROOT)
    print("\n".join(bad) if bad else f"{FILE}: every install uses it, nothing unpinned")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
