#!/usr/bin/env python3
"""The founder's collector release: build, sign, verify, publish (brief 326).

    python packaging/release.py keygen --out <folder outside the repo>
    python packaging/release.py release --key <path to release.pem> --api https://<api host> \\
        [--url https://<other place>/collector.exe] [--exe dist/collector.exe] [--rotate-to new-keys.pub] [--publish]

``release`` builds the two exes with PyInstaller (unless --exe is given), signs the manifest, verifies it with the
public keys the collector ships (packaging/release-key.pub) and writes dist/release-<version>.json. Without --url the
manifest points at the API itself (brief 331): --publish registers the release for canary sites and uploads the exe,
which the API keeps only if it matches what was signed. With --url (hosted elsewhere on the API host) it first
downloads that and compares it. ``COLLECTOR_RELEASE_API_KEY``, an admin key, comes from the environment. The private key is read from the path given,
never copied, never printed. Its passphrase is typed, never an argument. Runbook: docs/runbooks/collector-release-keys.md.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Optional

import httpx

from collector import __version__, signing
from collector.errors import CollectorError
from collector.updater import MAX_EXE_BYTES, sha256_file

PACKAGING = Path(__file__).resolve().parent
COLLECTOR = PACKAGING.parent
REPO = COLLECTOR.parents[1]
API_KEY_ENV = "COLLECTOR_RELEASE_API_KEY"
PART_BYTES = 4 * 1024 * 1024            # the API takes the file in parts of this size


class ReleaseError(CollectorError):
    code = "COLLECTOR_RELEASE_REFUSED"


def _outside_repo(path: Path) -> Path:
    p = Path(path).resolve()
    if p == REPO or REPO in p.parents:
        raise ReleaseError(f"{p} is inside the repository; keep release keys outside it")
    return p


def keygen(out: Path, passphrase: bytes) -> str:
    """Write release.pem (encrypted) and release-key.pub into ``out``. Never overwrites."""
    out = _outside_repo(out)
    if not passphrase:
        raise ReleaseError("the private key needs a passphrase")
    pem, public = signing.generate_key(passphrase)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "release.pem").open("xb") as f:
        f.write(pem)
    (out / signing.KEY_FILE).write_text(public + "\n", encoding="utf-8")
    return public


def build() -> Path:  # pragma: no cover - PyInstaller, on the founder's Windows machine
    for spec in ("collector.spec", "updater.spec"):
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", "dist", "--workpath", "build",
                        f"packaging/{spec}"], cwd=COLLECTOR, check=True)
    return COLLECTOR / "dist" / "collector.exe"


def _exe_version(exe: Path) -> str:  # pragma: no cover - runs the built exe
    r = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=60, check=True)
    m = re.search(r"\d+\.\d+\.\d+", r.stdout)
    return m.group(0) if m else r.stdout.strip()


def make_release(*, key: Path, exe: Path, url: str, api: str, trusted: Path, out: Path,
                 passphrase: Callable[[], bytes], version: str = __version__,
                 rotate_to: Optional[Path] = None, exe_version: Callable[[Path], str] = _exe_version) -> Path:
    """Sign and verify; write the offer only if a collector in the field would accept it."""
    exe = Path(exe)
    got = exe_version(exe)
    if got != version:
        raise ReleaseError(f"{exe.name} says it is {got!r}, not {version!r}; bump __version__ and rebuild")
    size = exe.stat().st_size
    if not 0 < size <= MAX_EXE_BYTES:
        raise ReleaseError(f"{exe.name} is {size} bytes, outside 1..{MAX_EXE_BYTES}")
    doc = {"version": version, "url": url, "sha256": sha256_file(exe), "size": size}
    if rotate_to:
        doc["keys"] = list(signing.parse_keys(Path(rotate_to).read_text(encoding="utf-8")))
    text = json.dumps(doc)
    pem = _outside_repo(key).read_bytes()
    try:
        secret = passphrase() if b"ENCRYPTED" in pem else None
        offer = {"manifest": text, "signature": signing.sign_manifest(pem, text, secret)}
        keys = signing.parse_keys(Path(trusted).read_text(encoding="utf-8"))
        if not keys:
            raise ReleaseError(f"no public key in {trusted}; collectors built from it would refuse every release")
        signing.verify_offer(offer, keys, api)
    except signing.ReleaseError as e:
        raise ReleaseError(e.message) from e
    target = Path(out) / f"release-{version}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(offer), encoding="utf-8")
    return target


def api_url_for(api: str, version: str = __version__) -> str:
    """Where the API serves a release it hosts."""
    return f"{api.rstrip('/')}/collector/releases/{version}/collector.exe"


def publish(offer_file: Path, api: str, api_key: str, http: httpx.Client, exe: Optional[Path] = None) -> None:
    """Register the release for canary sites. Hosted by the API: upload ``exe``. Hosted elsewhere: check that file first."""
    offer = json.loads(Path(offer_file).read_text(encoding="utf-8"))
    manifest = json.loads(offer["manifest"])
    if manifest["url"] == api_url_for(api, manifest["version"]):
        _publish_and_upload(offer, manifest, api, api_key, http, exe)
        return
    digest, got = hashlib.sha256(), 0
    with http.stream("GET", manifest["url"]) as r:          # no API key: the download needs none
        r.raise_for_status()
        for chunk in r.iter_bytes(1 << 20):
            got += len(chunk)
            if got > manifest["size"]:
                break
            digest.update(chunk)
    if got != manifest["size"] or digest.hexdigest() != manifest["sha256"]:
        raise ReleaseError(f"the file at {manifest['url']} does not match the signed manifest; not published")
    r = http.post(api.rstrip("/") + "/collector-fleet/releases", json=offer, headers={"X-API-Key": api_key})
    if r.status_code != 201:
        raise ReleaseError(f"the API did not take the release (HTTP {r.status_code})")


def _publish_and_upload(offer: dict, manifest: dict, api: str, api_key: str, http: httpx.Client,
                        exe: Optional[Path]) -> None:
    if exe is None or Path(exe).stat().st_size != manifest["size"] or sha256_file(Path(exe)) != manifest["sha256"]:
        raise ReleaseError(f"{exe} does not match the signed manifest; not published")
    base, headers = api.rstrip("/"), {"X-API-Key": api_key}
    r = http.post(f"{base}/collector-fleet/releases", json=offer, headers=headers)
    if r.status_code not in (201, 409):                      # 409: registered before, the upload was cut: go on
        raise ReleaseError(f"the API did not take the release (HTTP {r.status_code})")
    with Path(exe).open("rb") as f:
        for n, chunk in enumerate(iter(lambda: f.read(PART_BYTES), b"")):
            r = http.put(f"{base}/collector-fleet/releases/{manifest['version']}/file/{n}", content=chunk,
                         headers={**headers, "Content-Type": "application/octet-stream"})
            if r.status_code == 409 and "already stored" in r.text:
                return
            if r.status_code != 200:
                raise ReleaseError(f"the API did not take part {n} of the file (HTTP {r.status_code})")
    if not any(x["version"] == manifest["version"] and x["file_ready"] for x in r.json()["items"]):
        raise ReleaseError("the API does not report the file as stored")


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - prompts and PyInstaller
    ap = argparse.ArgumentParser(prog="release.py", description="Build, sign, verify and publish a collector release.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("release")
    r.add_argument("--key", type=Path, required=True)
    r.add_argument("--url", help="download from elsewhere on the API host; default: the API keeps and serves it")
    r.add_argument("--api", required=True)
    r.add_argument("--exe", type=Path, help="an already built collector.exe; default: build now")
    r.add_argument("--rotate-to", type=Path, help="public key file collectors should trust from this release on")
    r.add_argument("--publish", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "keygen":
            first = getpass.getpass("Passphrase for the new key: ")
            if first != getpass.getpass("Again: "):
                raise ReleaseError("the passphrases differ")
            keygen(a.out, first.encode("utf-8"))
            print(f"Wrote {a.out / 'release.pem'} (keep offline) and {a.out / signing.KEY_FILE}")
            return 0
        api_key = os.environ.get(API_KEY_ENV, "")
        if a.publish and not api_key:
            raise ReleaseError(f"set {API_KEY_ENV} to publish")
        exe = a.exe or build()
        url = a.url or api_url_for(a.api)
        offer = make_release(key=a.key, exe=exe, url=url, api=a.api, rotate_to=a.rotate_to,
                             trusted=PACKAGING / signing.KEY_FILE, out=COLLECTOR / "dist",
                             passphrase=lambda: getpass.getpass("Release key passphrase: ").encode("utf-8"))
        print(f"Signed and verified: {offer}")
        if not a.publish:
            where = f"Upload {exe} to {a.url}, then run" if a.url else "Run"
            print(f"{where} again with --exe {exe} --publish")
            return 0
        with httpx.Client(timeout=60, follow_redirects=False) as http:
            publish(offer, a.api, api_key, http, exe)
        print("Published to canary sites. Promote it on Admin > Collectors once a canary runs it.")
        return 0
    except (CollectorError, FileExistsError, FileNotFoundError, httpx.HTTPError) as e:
        print(f"{getattr(e, 'code', type(e).__name__)}: {getattr(e, 'message', e)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
