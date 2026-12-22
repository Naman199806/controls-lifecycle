# 326 The collector only runs updates we signed

The collector updates itself daily and checks a SHA-256 that comes from the same server as the file. If that server were taken over, both could be replaced. Plant IT will ask about this first.

1. Releases are signed with a private key that never touches the repo, the server or CI logs. The collector ships with the public key. `require_signature` becomes on by default; a missing or wrong signature means the update is refused, the running version stays and the fleet page shows why.
2. A release script the founder runs: build, sign with a key file path given at run time, verify, publish. A runbook covers creating the key, storing it offline, replacing it (the collector trusts a current and a next public key) and what to do if it leaks.
3. No downgrades: an older signed version is refused unless an admin allows that exact version.
4. Collectors already installed without signature checks get one documented upgrade path.
5. Tests generate throwaway keys at run time. Cover: good, tampered file, wrong key, missing signature, downgrade, key replacement, power loss half way. No key is committed, not even a test one.
6. Update the questionnaire answer.

Owns: `services/collector` updater, the release script, the fleet page's update status, the runbook and tests. Read-only toward plant systems, as always.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
