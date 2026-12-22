# Signing the collector (manual step)

This page is the Windows (Authenticode) signature. The signature the updater always requires is a different one, on the release
manifest: [collector-release-keys.md](../runbooks/collector-release-keys.md). Plant IT will check that the installer comes from us and was not changed. The CI build produces **unsigned** artifacts on purpose:
a signing certificate is a secret and it never goes into the repository, a workflow file or a chat. Signing is done by a person who holds
the certificate, on their own machine, before a release is handed to a plant.

## What gets signed

| File | Why |
|---|---|
| `collector.exe`, `collector-updater.exe` | Inside the MSI. The updater checks the Authenticode signature of a downloaded `collector.exe` when `require_authenticode = true`. |
| `ControlsLifecycleCollector-<version>.msi` | What IT double-clicks or deploys. |

Sign the two exes first, then build the MSI around the signed exes, then sign the MSI. CI uploads the unsigned exes next to the MSI, so
the person signing can rebuild with `wix build` from the same sources (`packaging/collector.wxs`).

## Steps (Windows, Windows SDK installed)

```
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /n "<certificate subject>" dist\collector.exe dist\collector-updater.exe
wix build -arch x64 -d Version=<version> -d DistDir=dist -o dist\ControlsLifecycleCollector-<version>.msi packaging\collector.wxs
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /n "<certificate subject>" dist\ControlsLifecycleCollector-<version>.msi
signtool verify /pa /v dist\ControlsLifecycleCollector-<version>.msi
```

Use an EV or OV code-signing certificate held in a hardware token or a cloud HSM. Always timestamp, so the signature stays valid after the
certificate expires.

## Then

1. Publish the signed MSI and its SHA-256 (`Get-FileHash`) where the pilot plant downloads it.
2. For auto-update, release the Authenticode-signed `collector.exe` with `packaging/release.py release --exe` (see
   [collector-release-keys.md](../runbooks/collector-release-keys.md)). Plants that also insist on Authenticode set
   `require_authenticode = true` in `updater.toml`.
3. Tell IT how to check: right-click the MSI, Properties, Digital Signatures; or `Get-AuthenticodeSignature <file>` must say `Valid`.

## Never

- Commit `.pfx`, `.p12`, `.snk` or a password. `.gitignore` blocks them and `services/collector/tests/test_packaging.py` fails if a
  key or certificate file lands in `packaging/`.
- Put the certificate or its password in a GitHub secret for the CI build until the lead architect decides how signing keys are held.
