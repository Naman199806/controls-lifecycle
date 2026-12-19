#!/usr/bin/env python3
"""Release step (ours, not the customer's): sign preflight.py and write SHA256SUMS + preflight.py.sig.

    python sign.py --key /secure/path/preflight-signing-key.pem [--file preflight.py]

The private key lives outside the repository (a release manager's vault); this script only reads it from the path
you give and never prints or copies it. The signature is RSA-SHA256 so a plant can check it with a stock
``openssl dgst`` or PowerShell, no extra software. The matching public key is published on the trust page.
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import sys


def sign(key_path: str, file: str) -> tuple[str, bytes]:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    data = pathlib.Path(file).read_bytes()
    key = serialization.load_pem_private_key(pathlib.Path(key_path).read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 3072:
        raise ValueError("the signing key must be RSA, at least 3072 bits")
    sig = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    return hashlib.sha256(data).hexdigest(), sig


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True)
    ap.add_argument("--file", default=str(pathlib.Path(__file__).with_name("preflight.py")))
    a = ap.parse_args()
    digest, sig = sign(a.key, a.file)
    f = pathlib.Path(a.file)
    f.with_name(f.name + ".sig").write_bytes(sig)
    f.with_name("SHA256SUMS").write_text(f"{digest}  {f.name}\n", encoding="utf-8")
    print(f"signed {f.name}: sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
