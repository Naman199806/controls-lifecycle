# 59 Windows installer for the on-prem collector

Why: a pilot plant must install the collector without our help.

Own: `services/collector/packaging/**` (new), `services/collector/src/collector/service.py` (new) + tests, `.github/workflows/collector-installer.yml` (new, `workflow_dispatch` only),
`docs/runbooks/collector-install.md` (new). Read `services/collector` first; do not change its HTTP-only boundary.

- Build a single-file executable (PyInstaller) and a Windows installer (Inno Setup script) that installs to Program Files, writes config to ProgramData, and registers a Windows service
  (pywin32 or a NSSM-free approach) that starts the collector at boot. Uninstaller removes the service and binaries but keeps config unless asked.
- First-run config: API URL + API key (stored with Windows DPAPI, never plain text), folders to watch. A `collector doctor` command checks connectivity, key scope, folder access and prints clear fixes.
- Read-only toward plant systems: the collector only reads exported files from folders; it never connects to PLCs.
- Tests run on Linux for the logic (config, DPAPI wrapper behind an interface, doctor checks with fakes). The workflow builds the installer on `windows-latest` and uploads it as an artifact; it runs only when triggered by hand.
- Runbook with screenshots-in-words: requirements, install, configure, verify, update, uninstall, troubleshooting.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, and any file another wave-13 brief owns. You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility, risk or quantities. Commit, push, open the PR. Final report under 200 words.
