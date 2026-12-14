# 209 Unslop the UI

Depends on 208 (Base UI parts). Start after 208 is merged.

Why: Racklore works, but it still has the tells of a generated UI: 94 uppercase tracked labels in 62 files, 275 arbitrary pixel values in 167 files, 12 pulsing elements, two emoji, pills everywhere (96 `rounded-full`), and screens where every card looks the same. Plant people judge a tool in seconds; it should look like it was built for a production line.

Use the vendored skill at `.claude/skills/unslop/` (by Damir Sokolovsky, CC BY 4.0; keep its credit). Read `SKILL.md`, `references/signs.md` and `references/tokens.md` before editing. Run `/unslop` on each screen below. This is **polish mode across the app, full passes on the shell and the top screens**: keep features, content, routes and section order.

Own: `apps/web/app/globals.css` tokens, `components/shell/**`, `components/ui/**` styling only (208 owns behaviour), and the page components of the screens listed. Text changes may break specs: update the specs' expected text in the same commit and list every changed string in the PR.

## Direction (fixed; don't ask, this is the decision)
- **Product.** Racklore helps line owners, maintenance and plant managers keep a production line running and prove what each fix recovered.
- **Character.** exact, calm, shop-floor practical.
- **World.** The plant floor: andon lights, machine nameplates, shift boards, paper work orders, steel and painted safety yellow.
- **Moments.** (1) the downtime and availability chart on a line's home; (2) the line map (stations in flow, bottleneck marked) from 196. These two get the colour and the craft; everything else is quiet.
- **Signature.** An andon status stripe: a thin left edge in green/amber/red on a line or machine card and on the ticket header, meaning running / degraded / stopped. Only for real status, used the same way everywhere. Nothing else gets a coloured edge.
- Keep Inter and JetBrains Mono. Numbers in tabular figures and mono where they are measurements.

## Passes (in the skill's order: spacing, colour, icons, copy, type, layout, details, visuals, motion)
- Spacing on the 4px grid; replace arbitrary px with scale steps unless it centres something exactly.
- Colour: tinted neutrals from the plant world, one accent used once or twice per screen; status colours only for status.
- Labels in sentence case, no wide tracking. Remove emoji. One icon set, one size, one stroke.
- Copy: plain plant words, changes always with a reference ("+12 min vs last week"), no exclamation marks, no trailing periods on buttons.
- Pills only for real chips; radius by size.
- Charts: one or two series, muted grid, mono labels, one highlight.
- Motion: no pulsing except one live data dot where data is truly live; respect reduced motion.

## Screens, in order
App shell (sidebar, header, role control, search) → Home for each role → Plant page → Line home (moment 1) → Line map / setup (moment 2) → Machine page and record → Tickets list and ticket page → Team queue and shift board → Projects board → Work orders → Settings. Then a light sweep of every other page with the signs list only.

## Done means
- Before/after screenshots (1440 and 390) for each listed screen attached to the PR.
- Audit list from `signs.md` re-run: zero uppercase tracked labels, zero emoji, arbitrary px only where justified (listed), pulse only on the live dot.
- 44px tap targets, contrast AA, crawl and audit specs green; web tests, tsc, lint, build. Run specs one file at a time (`--workers=1`) or let CI run them.
- Normal PR. Report under 200 words.
