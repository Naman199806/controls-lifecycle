#!/usr/bin/env python3
"""Every Docker pull in a workflow is retried (brief 320).

* no ``services:`` / ``container:`` images: the runner pulls them and we cannot retry (use docker_images.py postgres);
* ``docker build | pull | compose build/up`` goes through scripts/ci/retry.sh;
* ``docker run`` comes after docker_images.py has pulled in the same job;
* the buildx actions, which cannot be wrapped, appear a second time as the retry step.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WRAPPED = re.compile(r"\bdocker (build|pull|buildx build|compose\b.* (build|up|pull))\b")
ACTIONS = ("docker/setup-buildx-action", "docker/build-push-action")


def check(root: Path = ROOT) -> list[str]:
    bad = []
    for path in sorted((root / ".github" / "workflows").glob("*.yml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for job, spec in (doc.get("jobs") or {}).items():
            where = f"{path.name}: job {job}"
            if spec.get("container") or any("image" in s for s in (spec.get("services") or {}).values()):
                bad.append(f"{where}: service or container image is pulled without a retry")
            steps = spec.get("steps") or []
            pulled = False
            for step in steps:
                for line in str(step.get("run", "")).replace("\\\n", " ").splitlines():
                    if WRAPPED.search(line) and "scripts/ci/retry.sh" not in line:
                        bad.append(f"{where}: {line.strip()[:80]}: not retried")
                    if re.search(r"\bdocker run\b", line) and not pulled and "--pull=never" not in line:
                        bad.append(f"{where}: {line.strip()[:80]}: pull the image first")
                    pulled = pulled or "scripts/ci/docker_images.py" in line or "scripts/ci/retry.sh docker build" in line
            for action in ACTIONS:
                if sum(str(s.get("uses", "")).startswith(action) for s in steps) == 1:
                    bad.append(f"{where}: {action} has no retry step")
    return bad


if __name__ == "__main__":
    found = check()
    print("\n".join(found) if found else "every Docker pull in CI is retried")
    sys.exit(1 if found else 0)
