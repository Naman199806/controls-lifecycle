# Collector release keys (brief 326)

The collector installs an update only when **our key signed it**. The server that serves the file cannot make a release:
it never has the private key. For the person who releases (the founder); the upgrade steps at the end are for plant IT.

| Thing | Where it lives |
|---|---|
| Private key `release.pem` (passphrase protected) | Offline only. Never in the repo, on a server, in CI, in chat or in a ticket. |
| Public keys, current and next | `services/collector/packaging/release-key.pub` (committed), installed to `C:\Program Files\ControlsLifecycle\Collector\release-key.pub` |

## Create the keys (once)

Make **two**, so there is always a next key already trusted. On your own machine, in folders outside the repository:

```
cd services/collector
python packaging/release.py keygen --out E:\release-key-current
python packaging/release.py keygen --out F:\release-key-next
```

Each asks for a passphrase and never overwrites. Put the two `release-key.pub` lines into
`packaging/release-key.pub` (current first, next second), commit that file, and build the MSI from that commit.

## Store them offline

- Each private key on its own encrypted USB stick, kept in two different places. Passphrases in a password manager, not on the stick.
- One spare copy of each, sealed. Losing both keys means every plant needs a manual MSI upgrade.
- Plug a stick in only to release, on a machine you trust; unplug it afterwards. The next key stays in the drawer.

## Release

1. Bump the version in `services/collector/pyproject.toml` and `collector/__init__.py`. Merge.
2. From `services/collector`, with `.[windows]` installed:
   `python packaging/release.py release --key E:\release-key-current\release.pem --api https://<api>`
   It builds, checks the exe's `--version`, signs, verifies with the committed public keys and writes `dist/release-<version>.json`.
   The signed manifest points at the API itself (`https://<api>/collector/releases/<version>/collector.exe`).
3. Publish to canary sites: set `COLLECTOR_RELEASE_API_KEY` (an admin API key) in your shell, then run step 2 again with
   `--exe dist\collector.exe --publish`. It registers the release and uploads the exe in 4 MB parts. The API keeps the file
   only if it hashes to what you signed, and never changes it afterwards. If the upload is cut, run the same command again.
4. Promote on **Admin > Collectors** once a canary runs it. **Pause** stops the offer until you resume; **Halt** ends it.

The API stores the file in object storage (`DOCUMENT_STORE=s3` in production; a local disk that is wiped on redeploy would
lose it). To host it elsewhere on the API host, pass `--url`: upload the file there first, and publishing checks it.

## Replace a key (planned)

A collector trusts the keys in its `release-key.pub`. A signed release can replace them: make the new key with `keygen`,
write a file with the two public lines that should be trusted from now on, and release with `--rotate-to that-file`.
The list must contain the key you sign with. Collectors write the new list only after the new version has run healthily
(a rolled-back release changes nothing). Then commit the same two lines to `packaging/release-key.pub`, so new MSIs match.

Example, retiring `current`: sign with `next`, `--rotate-to` a file holding `next` and `new`.

## If a private key leaks

1. **Halt** every release you did not make (Admin > Collectors), and change the admin API keys and server credentials.
2. Sign a release with the **other** key and `--rotate-to` a file holding that key and a new one. Publish and promote it.
3. On Admin > Collectors, check every site reports that version. **A collector that has not installed it still trusts the
   leaked key**: upgrade it by MSI, or set `enabled = false` in its `updater.toml` until you can.
4. Commit the new public lines and build a new MSI. Destroy the leaked key's copies.
5. If **both** keys leaked, do not rely on automatic updates: ask plants to set `enabled = false`, make two new keys and
   send a new MSI to be installed by hand, with its SHA-256 sent separately.

Tell the affected plants what happened and when.

## Going back to an older version (plant administrator)

An older release is refused even when it is correctly signed. To allow **exactly one** version, once, from an
administrator prompt on the plant PC, with the signed offer file we send you:

```
"C:\Program Files\ControlsLifecycle\Collector\collector-updater.exe" --allow-version 1.2.0
"C:\Program Files\ControlsLifecycle\Collector\collector-updater.exe" --release C:\path\release-1.2.0.json
```

The version you left is not installed again; the next newer one is.

## Upgrade a collector installed without signature checks (the one path)

Every collector installed before this release accepts whatever the server offers. **Do not send it the fix as an
automatic update**: that replaces only `collector.exe`, not the updater that does the checking.

1. We give you the new MSI and, by a separate channel, its SHA-256. Check it: `Get-FileHash <msi>` (and Authenticode when signed).
2. Install it over the old one: `msiexec /i ControlsLifecycleCollector-<version>.msi /qn`. Config, key and queue stay.
3. In `C:\ProgramData\ControlsLifecycle\Collector\updater.toml`: delete any `require_signature` line (checks are on by
   default now). If you had `require_signature = true` to insist on an Authenticode signature, add `require_authenticode = true`.
4. Confirm `C:\Program Files\ControlsLifecycle\Collector\release-key.pub` holds two key lines, then run
   `collector-updater.exe --check-only`.

Sites installed with the older Inno Setup exe have no updater: install the MSI the same way.

## Still waiting for the founder

- The two release keys (above). `packaging/release-key.pub` is empty, so every collector refuses every update.
- A code-signing certificate (`docs/pilot/collector-signing.md`).
