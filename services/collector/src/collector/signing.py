"""Ed25519 signatures on collector releases (briefs 302, 326). One place decides whether a release is ours.

An offer is ``{"manifest": "<JSON text>", "signature": "<base64>"}``; the signature covers the manifest text byte for
byte. The private key stays offline with Racklore (``packaging/release.py``); a plant PC holds only public keys, in
``release-key.pub`` in the program folder, which only an administrator can write. Two are trusted: the current one and
the next. A signed manifest may carry ``keys`` (one or two) to replace them; the signer's key must be one of them.

No trusted key, a missing or wrong signature, or a malformed manifest all mean: do not install.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from collector.updater import MAX_MANIFEST_BYTES, Manifest, UpdateError, parse_manifest

KEY_FILE = "release-key.pub"          # one base64 public key (32 raw bytes) per line; "#" starts a comment
MAX_KEYS = 2                          # the current key and the next one


class ReleaseError(UpdateError):
    code = "COLLECTOR_RELEASE_REFUSED"


@dataclass(frozen=True)
class Verified:
    release: Manifest
    next_keys: tuple[str, ...] = ()   # empty: the trusted keys stay as they are


def _public_key(b64: str) -> Ed25519PublicKey:
    try:
        return Ed25519PublicKey.from_public_bytes(base64.b64decode(b64, validate=True))
    except (binascii.Error, ValueError, TypeError) as e:
        raise ReleaseError("a release public key is not valid base64 Ed25519") from e


def parse_keys(text: str) -> tuple[str, ...]:
    keys = tuple(line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#"))
    if len(keys) > MAX_KEYS:
        raise ReleaseError(f"at most {MAX_KEYS} release public keys are trusted (current and next)")
    for k in keys:
        _public_key(k)
    return keys


def load_trusted_keys(program_dir: Path) -> tuple[str, ...]:
    f = Path(program_dir) / KEY_FILE
    keys = parse_keys(f.read_text(encoding="utf-8")) if f.is_file() else ()
    if not keys:
        raise ReleaseError(f"no release public key in {f}; updates are off until it is installed")
    return keys


def store_keys(program_dir: Path, keys: Iterable[str]) -> None:
    """Replace the trusted keys in one step, so a power cut leaves the old file or the new one."""
    f = Path(program_dir) / KEY_FILE
    tmp = f.with_name(f.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as out:
        out.write("".join(f"{k}\n" for k in keys))
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, f)


def _manifest_text(offer: Any) -> str:
    text = offer.get("manifest") if isinstance(offer, Mapping) else None
    if not isinstance(text, str):
        raise ReleaseError("release offer needs a manifest and a signature")
    if len(text.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise ReleaseError("release manifest is too large")
    return text


def _signer(text: str, signature: Any, trusted: Iterable[str]) -> str:
    if not isinstance(signature, str) or not signature:
        raise ReleaseError("the release has no signature")
    try:
        sig = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ReleaseError("release signature is not valid base64") from e
    for key in trusted:
        try:
            _public_key(key).verify(sig, text.encode("utf-8"))
            return key
        except InvalidSignature:
            continue
    raise ReleaseError("release signature does not match: the manifest was not signed with our key")


def _read(text: str, api_url: str, signer: Optional[str]) -> Verified:
    try:
        raw = json.loads(text)
    except ValueError as e:
        raise ReleaseError("release manifest is not JSON") from e
    if not isinstance(raw, dict):
        raise ReleaseError("release manifest is not an object")
    try:
        release = parse_manifest(raw, api_url)       # well formed, and downloaded over HTTPS from the API's own host
    except UpdateError as e:
        raise ReleaseError(e.message) from e
    if "keys" not in raw:
        return Verified(release)
    keys = raw["keys"]
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
        raise ReleaseError("release manifest 'keys' must list one or two public keys")
    next_keys = parse_keys("\n".join(keys))
    if not next_keys or (signer is not None and signer not in next_keys):
        raise ReleaseError("release manifest 'keys' must keep the key that signed it")
    return Verified(release, next_keys)


def verify_offer(offer: Any, trusted: Iterable[str], api_url: str) -> Verified:
    """The release inside ``offer`` when one of ``trusted`` signed it; otherwise ReleaseError."""
    text = _manifest_text(offer)
    return _read(text, api_url, _signer(text, offer.get("signature"), trusted))


def read_unsigned(offer: Mapping[str, Any], api_url: str) -> Verified:
    """Only for a PC whose administrator switched signature checks off. Never replaces keys."""
    raw = _manifest_text(offer) if "manifest" in offer else json.dumps(offer)
    return Verified(_read(raw, api_url, None).release)


# ---- release tooling (Racklore's side; never run on a plant PC) --------------------------------------
def generate_key(passphrase: Optional[bytes] = None) -> tuple[bytes, str]:
    """(private key PEM, encrypted when a passphrase is given; public key base64)."""
    key = Ed25519PrivateKey.generate()
    enc = serialization.BestAvailableEncryption(passphrase) if passphrase else serialization.NoEncryption()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, enc)
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return pem, base64.b64encode(pub).decode("ascii")


def sign_manifest(private_pem: bytes, manifest: str, passphrase: Optional[bytes] = None) -> str:
    try:
        key = serialization.load_pem_private_key(private_pem, password=passphrase)
    except (ValueError, TypeError) as e:
        raise ReleaseError("cannot open the release key: wrong or missing passphrase, or not a key file") from e
    if not isinstance(key, Ed25519PrivateKey):
        raise ReleaseError("the release key must be an Ed25519 key")
    return base64.b64encode(key.sign(manifest.encode("utf-8"))).decode("ascii")
