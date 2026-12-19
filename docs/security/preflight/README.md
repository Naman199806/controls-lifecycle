# Pre-flight tool for the collector host

A small script plant IT runs **on the collector host** before install (and again when something changes). It prints a
pass / fail report to attach to the change ticket. **It sends no plant data anywhere.**

```
python preflight.py --api https://<api-host> --opcua opc.tcp://10.1.2.3:4840 --trusted-certs C:\racklore\trusted
```

| Check | Tells you | If it fails |
|---|---|---|
| Outbound reach | DNS resolves and TCP 443 opens to the API host | firewall rule 1 or 3 in [ot-network-fit.md](../ot-network-fit.md) |
| TLS (inspection) | who issued the certificate this host is shown; WARN or FAIL when a gateway re-signs traffic | exempt the host from inspection, or install the gateway CA |
| HTTPS request | `GET /health` works through the proxy and firewall | proxy authentication, 403 / 407 |
| Proxy settings | the proxy this host would use (credentials hidden) | set `proxy` in the collector config |
| OPC UA endpoint | the server answers an OPC UA Hello (no session is opened) | port, endpoint URL, server connection limit |
| OPC UA certificate | server certificate dates and, with `--trusted-certs`, whether you trust it | renew, or trust it on the collector |

Exit code 0 = no failures, 1 = a failure, 2 = bad arguments. `--json` prints machine-readable output.

## What it does not do

It writes no file, opens no OPC UA session, reads no tag, sends no telemetry, and contacts only the hosts you name.
Python 3.9+, standard library only (the OPC UA certificate check also uses `asyncua` and `cryptography`, already on a
collector host with the OPC UA extra). A test reads the source and fails if it gains a subprocess call, a file write
or a hard-coded URL (`tests/security/test_preflight.py`).

## Check it is the file we published

Each release ships `preflight.py`, `preflight.py.sig` (RSA-SHA256, 3072-bit key) and `SHA256SUMS`.

```
certutil -hashfile preflight.py SHA256                   # Windows: compare with SHA256SUMS
openssl dgst -sha256 -verify racklore-preflight-public.pem -signature preflight.py.sig preflight.py   # "Verified OK"
```

The signing key's private half lives with the release manager, outside the repository (`sign.py` reads it from a
path and never prints it). **Status: planned 2027-01-31**: the release key has not been generated yet, so the
public key and a signed release are not published today; until then compare the SHA-256 on the trust page. Do not
run a copy whose hash or signature does not match.
