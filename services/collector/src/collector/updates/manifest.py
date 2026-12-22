"""The signed release manifest, as the side-folder installer and the fleet tooling use it. The rules live in
``collector.signing``, shared with the installed updater.

    manifest = {"version": "1.4.0", "url": "https://<api host>/...", "sha256": "<64 hex>", "size": <bytes>,
                "keys": ["<current>", "<next>"]}                                              # keys: optional
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from collector.signing import KEY_FILE, ReleaseError, generate_key, parse_keys, sign_manifest, verify_offer
from collector.updater import Manifest

Release = Manifest


def load_public_key(program_dir: Path) -> str:
    """The trusted keys file as text (one or two keys)."""
    f = Path(program_dir) / KEY_FILE
    if not f.is_file():
        raise ReleaseError(f"no release public key at {f}; updates are off until it is installed")
    return f.read_text(encoding="utf-8").strip()


def verify_release(offer: Mapping[str, Any], public_keys: str, api_url: str) -> Release:
    """The release inside ``offer`` when its signature checks out; otherwise ReleaseError."""
    return verify_offer(offer, parse_keys(public_keys), api_url).release


__all__ = ["KEY_FILE", "Release", "ReleaseError", "generate_key", "load_public_key", "sign_manifest", "verify_release"]
