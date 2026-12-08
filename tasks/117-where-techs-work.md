# 117 Meet techs where they already work: CMMS embed, Teams and Slack, the machine QR

Why (buyer panel rerun, Dec 8 2026, same 20 simulated plant buyers): price is no longer the blocker (nobody rejects $6K for the first line) and 18 of 20 would consider the free pilot, but trust is still the top reason to say no (9), habit doubled (6: "a second system next to my CMMS", "techs won't open another app at 2 a.m."), the IT/OT review would eat the 30-day pilot, messy data sounds like months of setup, and the $12K plant cap now reads as too expensive next to $6K per line. This brief fixes "another app": Racklore shows up inside the tools techs already use, without writing to any of them.

This brief OWNS: `apps/web/app/embed/**` (new: chrome-free pages for iframes), `apps/web/features/embed/**` (new), `packages/store/src/store/embed_tokens.py` (new) + tests, `db/migrations/0049_embed_and_chat.sql` (tenant tables, RLS: embed_token (scope: machine | line, allowed origins, expires, revoked), chat_install (platform teams | slack, workspace id, channel → line mapping, status), chat_log (question, answer id, asked_by display name)), `services/api/src/api/routes/embed.py` and `services/api/src/api/routes/chat.py` (new) + tests, `packages/ai/src/ai/features/chat_answer/**` (new; FakeLLM in tests; answers reuse troubleshoot and cite), `docs/where-techs-work/**` (new: one page per CMMS and chat tool), `tests/e2e/test_embed_chat.py`, `docs/screenshots/117/**`.

## Work
1. **Embeddable machine and line panels** (`/embed/machine/<id>?t=<token>`, `/embed/line/<id>?t=<token>`): the fault-to-fix card (open faults, PLC rung, manual page, spare on the shelf, last fixes), sized for a CMMS side panel or work-order tab, a Teams tab and an HMI browser. Token per machine or line, allowed origins (frame-ancestors), view-only, revocable. Setup guides for the CMMS tools that support embedded web panels or custom links (MaintainX, Fiix, UpKeep, Limble, Maximo, SAP PM): use each tool's own documented way to show a URL; never write into the CMMS.
2. **Teams and Slack**: a bot the plant installs (app manifest in `docs/where-techs-work/`). A tech types "F214 on robot 4" in the line's channel; Racklore replies in the thread with the cited fix, the spare status and a link. It answers only when asked, posts only replies, and maps channels to lines. Signing secrets stay in env vars; request signatures are verified; tests use recorded payloads, no network.
3. **Machine QR**: the QR label from brief 110 opens the floor card on a phone and, on a CMMS tablet, can open the embed instead (one label, both).
4. **Work-order link without writing**: a "copy Racklore link" button on each machine and fault so a tech can paste it into a work order themselves.

## Done means
Store/API tests incl. RLS, token scope, origin check and revoke; chat signature verification and reply tests with recorded payloads; AI tests with FakeLLM (answers cite, never claim a part is safe to install); web tests; e2e: embed a machine panel with a token, ask the Slack bot a fault question and get a cited reply. Screenshots of the embed at 360 and 480 px wide.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (116-120) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
