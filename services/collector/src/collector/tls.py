"""Which roots our HTTPS clients trust (brief 337): the computer's own certificate store and the public list shipped
inside the program.

A plant firewall or proxy that inspects TLS signs with its own root, which IT installs in Windows. httpx alone reads only
the shipped list, so behind such a proxy every upload failed although Windows itself was fine. The shipped list stays:
a fresh Windows PC fills its store only as programs ask it to.
"""
from __future__ import annotations

import ssl

import certifi

#: What to do when a certificate is refused; used by doctor.
CERTIFICATE_FIX = ("this network signs HTTPS with its own certificate (a proxy or firewall that inspects TLS): ask IT "
                   "for that root certificate, install it under Local Computer > Trusted Root Certification "
                   "Authorities, then restart the service")


def context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()             # the Windows ROOT and CA stores
    ctx.load_verify_locations(cafile=certifi.where())
    return ctx
