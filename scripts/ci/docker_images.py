#!/usr/bin/env python3
"""Docker pulls that survive a registry refusing them for a while (brief 320). Standard library only.

    python3 scripts/ci/docker_images.py pull IMAGE... [--dockerfile F] [--compose F]
    python3 scripts/ci/docker_images.py postgres [--shm-size 1g]     # the CI database, in place of a service container

A pull is tried three times, then from Google's read-through copy of Docker Hub (mirror.gcr.io) and tagged with the
original name, so the build or ``docker run`` that follows finds it locally.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

WAITS = (10, 30, 60)
POSTGRES = "pgvector/pgvector:pg16"


def mirror_of(image: str) -> str | None:
    """The mirror.gcr.io name of a Docker Hub image; None for images from another registry."""
    first, slash, _ = image.partition("/")
    if slash and ("." in first or ":" in first):
        return None
    return f"mirror.gcr.io/{image if slash else 'library/' + image}"


def pull(image: str, *, run: Callable = subprocess.call, sleep: Callable = time.sleep) -> None:
    mirror = mirror_of(image)
    for source in filter(None, (image, mirror)):
        for wait in WAITS:
            if run(["docker", "pull", source]) == 0:
                if source != image and run(["docker", "tag", source, image]) != 0:
                    break
                return
            print(f"::warning::docker pull {source} failed, waiting {wait} s", flush=True)
            sleep(wait)
    raise SystemExit(f"could not pull {image}")


def from_dockerfile(path: Path) -> list[str]:
    text = Path(path).read_text(encoding="utf-8")
    images = re.findall(r"(?m)^# syntax=(\S+)", text)
    stages: set[str] = set()
    for image, alias in re.findall(r"(?mi)^FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", text):
        if image not in stages and image != "scratch" and "$" not in image:
            images.append(image)
        stages.add(alias)
    return list(dict.fromkeys(images))


def from_compose(path: Path) -> list[str]:
    """Images a compose file pulls (a service with ``build`` makes its own)."""
    text = Path(path).read_text(encoding="utf-8")
    services = re.split(r"(?m)^services:\s*$", text)[-1]
    services = re.split(r"(?m)^(?=[^\s#])", services)[0]
    out = []
    for block in re.split(r"(?m)^(?=  [\w-]+:)", services):
        image = re.search(r"(?m)^    image:\s*([^\s#]+)", block)
        if image and not re.search(r"(?m)^    build:", block):
            out.append(image[1])
    return list(dict.fromkeys(out))


def postgres(shm_size: str | None) -> None:
    pull(POSTGRES)
    subprocess.check_call(["docker", "run", "-d", "--name", "ci-postgres", "-p", "5432:5432",
                           "-e", "POSTGRES_PASSWORD=postgres", *(["--shm-size", shm_size] if shm_size else []), POSTGRES,
                           # applying every migration locks every table; several fresh databases at once need the room
                           "-c", "max_locks_per_transaction=512"])
    for _ in range(60):
        # over TCP: the temporary server of the first start listens on the socket only
        if subprocess.call(["docker", "exec", "ci-postgres", "pg_isready", "-U", "postgres", "-h", "127.0.0.1"]) == 0:
            return
        time.sleep(2)
    subprocess.call(["docker", "logs", "ci-postgres"])
    raise SystemExit("postgres did not become ready")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pull")
    p.add_argument("images", nargs="*")
    p.add_argument("--dockerfile", action="append", default=[])
    p.add_argument("--compose", action="append", default=[])
    sub.add_parser("postgres").add_argument("--shm-size")
    args = parser.parse_args()
    if args.command == "postgres":
        return postgres(args.shm_size)
    images = [*args.images, *(i for f in args.dockerfile for i in from_dockerfile(f)),
              *(i for f in args.compose for i in from_compose(f))]
    for image in dict.fromkeys(images):
        pull(image)


if __name__ == "__main__":
    sys.exit(main())
