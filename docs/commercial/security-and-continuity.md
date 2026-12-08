# Security pack and continuity

The landing page `apps/landing/security.html` is the public summary. The pack itself is sent on request:

| Document | Source |
|---|---|
| Security overview for plant IT and OT | `docs/pilot/security-overview.md` (brief 111 keeps it current) |
| Vendor security questionnaire answers | `docs/pilot/security-questionnaire.md` |
| Data request checklist | `docs/pilot/data-request.md` |
| Security review and regression tests | `docs/security-review-2026-12.md`, `tests/security/` |

## Read-only, in plain words

Racklore cannot change anything in your plant. It reads files your people export; there is no code in the
product that writes to a PLC, robot, HMI, MES or CMMS. The optional collector watches an export folder and
sends files out over HTTPS; nothing comes back in.

## What if Racklore goes away

- **Export at any time**: installed base, spares matches, risk scores, plans and reports as CSV, Excel, JSON
  and PDF, through the app and the API.
- **Documented formats**: the API is described in `contracts/openapi.json`; exports are plain columns with
  headers.
- **Escrow**: a source-code escrow with a third-party agent can be added to an order on request (not yet set
  up; we discuss it per customer).
- **End of contract**: we export your data to you if you want it, delete the tenant and its files, revoke keys
  and invites, and confirm in writing within 10 business days (security overview, section 9).
