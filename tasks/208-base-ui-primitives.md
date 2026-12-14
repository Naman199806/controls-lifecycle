# 208 Interactive parts on Base UI

Why: our menus, dialogs, drawers, popovers, tooltips, selects, tabs and toasts are hand-rolled in `components/ui`. Each has had its own bugs (the More menu closing on scroll, focus traps, Escape handling, phones). Base UI (`@base-ui/react`, https://base-ui.com) gives unstyled, accessible parts we style ourselves, so we keep our look and lose the bugs.

Own: `apps/web/components/ui/**`, `apps/web/package.json` (add `@base-ui/react`), `app/layout.tsx` and `app/globals.css` only for the root setup below, browser specs under your own names. Agent 209 (unslop) runs after you and restyles; you change behaviour, not the look. Other agents run in parallel: stay in your files.

## Decisions (fixed)
- Install `@base-ui/react` (latest 1.x). Import by subpath (`@base-ui/react/menu`). No other UI library, no shadcn copy-in.
- **Keep every exported component name and prop of `components/ui`** so feature code doesn't change. Swap the inside, not the API. If a prop can't be kept, keep a thin adapter and list it in the PR.
- Root setup from the Base UI quick start: wrap the app in a `.root` element with `isolation: isolate` inside `<body>`; `body { position: relative; }` for iOS Safari dialog backdrops.
- Style with our Tailwind tokens and Base UI's state data attributes (`data-[open]`, `data-[highlighted]`, `data-[disabled]`). Same look as today.

## Swap, in this order (one commit each)
1. Menu (the More menus, row actions) → `menu`. Scroll inside stays open; keyboard and typeahead work.
2. Dialog, alert dialog (confirms) and drawer (phone sheets) → `dialog`, `alert-dialog`, `drawer`.
3. Popover and tooltip (including `[data-explain]` inline terms and the help "?" panel trigger) → `popover`, `tooltip`, `preview-card` where it's a hover card.
4. Select, combobox (search/assign pickers), checkbox, switch, radio group, number field → their Base UI parts; native `<select>` stays where a feature relies on it in tests, listed in the PR.
5. Tabs (line and machine tabs, section nav) → `tabs`; toast → `toast`.
6. Tap targets stay ≥ 44px on phones; focus rings visible; Escape and outside-click close; focus returns to the trigger.

## Tests first
Unit tests where logic exists; browser specs for each part: keyboard, scroll-inside-menu, focus return, Escape, phone 390px. Run the existing specs that use these parts one file at a time (`--workers=1`), or let CI run them if memory runs out. The crawl and audit specs must stay green.

Done means: web tests, tsc, lint, build, your specs. Normal PR listing any adapter or prop change. Report under 200 words.
