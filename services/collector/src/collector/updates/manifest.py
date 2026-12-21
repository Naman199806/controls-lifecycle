"""The signed release manifest.

A release is ``{"manifest": "<JSON text>", "signature": "<base64 Ed25519>"}``. The signature covers the manifest text
byte for byte, so there is no canonicalisation to get wrong. The private key stays offline with Racklore
(``python -m collector.updates sign``); the collector holds only the public key, in its program folder, which only an
administrator can write. No key, a bad signature or a malformed manifest all mean: do not install.

    manifest = {"version": "1.4.0", "url": "https://<api host>/...", "sha256": "<64 hex>", "size": <bytes>}
"""
from __future__ import annotations

import base64
import binascii
import json
from pathlib import Path
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from collector.updater import MAX_MANIFEST_BYTES, Manifest, UpdateError, parse_manifest

KEY_FILE = "release-key.pub"          # base64 of the 32 raw public key bytes


class ReleaseError(UpdateError):
    code = "COLLECTOR_RELEASE_REFUSED"


Release = Manifest


def load_public_key(program_dir: Path) -> str:
    f = Path(program_dir) / KEY_FILE
    if not f.is_file():
        raise ReleaseError(f"no release public key at {f}; updates are off until it is installed")
    return f.read_text(encoding="utf-8").strip()


def verify_release(offer: Mapping[str, Any], public_key_b64: str, api_url: str) -> Release:
    """The release inside ``offer`` when its signature checks out; otherwise ReleaseError."""
    manifest, signature = offer.get("manifest"), offer.get("signature")
    if not isinstance(manifest, str) or not isinstance(signature, str):
        raise ReleaseError("release offer needs a manifest and a signature")
    data = manifest.encode("utf-8")
    if len(data) > MAX_MANIFEST_BYTES:
        raise ReleaseError("release manifest is too large")
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64, validate=True))
        key.verify(base64.b64decode(signature, validate=True), data)
    except InvalidSignature as e:
        raise ReleaseError("release signature does not match: the manifest was not signed with our key") from e
    except (binascii.Error, ValueError) as e:
        raise ReleaseError("release key or signature is not valid base64 Ed25519") from e
    try:
        raw = json.loads(manifest)
    except ValueError as e:
        raise ReleaseError("release manifest is not JSON") from e
    if not isinstance(raw, dict):
        raise ReleaseError("release manifest is not an object")
    try:
        return parse_manifest(raw, api_url)          # well formed, and downloaded over HTTPS from the API's own host
    except UpdateError as e:
        raise ReleaseError(e.message) from e


# ---- release tooling (Racklore's side; never run on a plant PC) --------------------------------------
def generate_key() -> tuple[bytes, str]:
    """(private key PEM, public key base64)."""
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return pem, base64.b64encode(pub).decode("ascii")


def sign_manifest(private_pem: bytes, manifest: str) -> str:
    key = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ReleaseError("the release key must be an Ed25519 key")
    return base64.b64encode(key.sign(manifest.encode("utf-8"))).decode("ascii")
