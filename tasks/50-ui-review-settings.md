# 50 UI: review queue and settings

Own: `apps/web/app/review/**`, `apps/web/app/settings/**`, `apps/web/app/invite/**`, `apps/web/features/review/**`,
`apps/web/features/api-keys/**`, `apps/web/features/tenants/**`, `docs/screenshots/50/**`.
(`tenant-provider.tsx` and `tenant-switcher.tsx` are yours; brief 47 only imports them — keep their exports.)

- **Review queue**: two-pane on desktop (list left, detail right), single pane + full-screen detail on mobile.
  List item: CatalogNo, proposed status as StatusPill, confidence bar, source domain, age. Detail: the supporting quote highlighted in the source excerpt,
  source link, verification status, Confirm (primary) / Reject (with reason). Keyboard: j/k to move, c confirm, r reject (shown in a small hint).
  Unverified/rejected cannot be confirmed (disabled + reason). Keep optimistic update + rollback. Empty state explains the queue.
- **Settings layout**: left sub-nav (Team, API keys, Company). **Team** shows member **email** and name (not raw user IDs; fall back to "Invited user" if missing),
  role select, invite form, pending invites list with copy link. **API keys**: table, create dialog that shows the key once with copy + warning, revoke with confirm.
- **Company**: read-only tenant name/id with copy (no new API).
- **Invite accept page** restyled as a centered card.
- If the members API does not return email, note it under "Integration notes" (API change for a later brief) and use the mock.

## Rules for all wave-11 UI briefs
- Read `docs/design-system.md` first. Use the tokens and `components/ui/primitives.tsx`; no raw palette classes in code you touch.
- Stay inside the files you own. Missing primitive → build it in your feature folder, list it under "Promote to components/ui".
- Keep every existing behaviour, API call and mock. This is a redesign, not a rewrite of data logic. Existing tests must still pass.
- Four states on every list (loading skeleton, empty, error, data). Works at 390px. Trust labels per the design doc.
- Screenshots: `docs/screenshots/<brief>/` at 1440×900 and 390×844 (use `npx playwright screenshot` against `npm start` in mock mode). Embed them in the PR body so Naman can review before merge.
- Before finishing, in `apps/web`: `npm run lint`, `npm run build`, `npm test`, `npm run check:api`. All must pass.
