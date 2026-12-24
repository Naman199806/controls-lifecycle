# 337 Install it on a real Windows PC, every week

The installer and the built programs are only tried by a workflow someone starts by hand. A pilot starts with an engineer double-clicking that file.

1. A GitHub Windows runner builds the installer, installs it silently and by the written steps, signs in with a one-time code, reads a folder and a live source (334, if merged; else the folder), shows up on the fleet page and sends data to a real API and Postgres.
2. It then updates to a second signed build (key made at run time), rolls back a broken one, survives a service restart and a reboot-like stop, and uninstalls leaving nothing behind but the logs the guide mentions.
3. No administrator rights beyond the install. Behind a proxy with its own certificate. With a virus scanner on. With no internet at all: the messages say what to do.
4. Measure: install time, memory and CPU after an hour of reading 1,000 tags, disk used. Put the numbers in the install guide.
5. Runs weekly and on any change to the collector's packaging. A failure opens the same issue the other nightly jobs use.

Owns: the installer workflow, packaging, the install guide and the fixes it needs. No key or certificate is committed.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
