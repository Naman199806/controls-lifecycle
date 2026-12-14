# 206 Who can do what: permissions and audit across the new modules

Why: five roles, teams, restricted tickets, controlled line book sections, guest links and public shift boards now exist. A plant's IT and quality people will ask "who can change a setpoint, see a restricted ticket, or open the board without logging in?" We need one clear answer and a log.

Own: new `features/permissions/**`, `services/api` permission checks (a shared dependency, not copy-pasted per route), `features/audit/**`, admin pages, tests under your own names. Coordinate with 203 via integration notes (it touches the same routes).

1. **Permission matrix** (fixed defaults, admin can tighten, never loosen below safety rules): per role and team, for tickets (create, comment, assign, close, see restricted), projects (edit, post status), line book (edit general, propose change, approve per section type), teams/routing (edit), connections (edit), plant settings (edit). Shown as a readable table in Settings › Permissions.
2. **Server enforcement:** one dependency checks every write route; a test lists all write routes and fails if any lacks a check.
3. **Audit log:** every write (who, when, what, before/after summary, IP/device type) for tickets, line book, routing, permissions, connections, guest/board links. Settings › Audit with filters and CSV export. Append-only.
4. **Links without login:** shift board and guest links are listed in one place with who made them, when they expire, last opened; one-click revoke; default expiry 30 days for boards, 7 days for guests.
5. **SSO readiness:** document how roles map from an identity provider group (no SSO build yet); session timeout setting per plant.
6. Tests first: permission unit tests per role; API tests that each role is refused where it should be; audit append-only test; browser specs for matrix page, audit filter/export, revoke link.

Done means: API tests, web tests, tsc, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
