# 304 A UI that works on the floor

Why: on the floor people wear gloves, use cheap Android tablets mounted near machines, work in glare and noise, and many operators read Spanish first.

Own: `apps/web/lib/i18n/**` (new), `apps/web/messages/**` (new), `apps/web/features/floor-mode/**`, and string changes in the floor pages (my work, machine, capture, handover, rounds, live strip).

1. **Spanish for floor pages:** an i18n layer (next-intl or a small typed dictionary) with English and Spanish for every floor-page string; the person picks a language in their profile; numbers and dates follow the locale. KPI names keep their cited definitions (translated label, same definition id).
2. **Glove mode:** a per-device setting that makes touch targets at least 56 px, spacing larger, and swipe actions also buttons.
3. **Glare mode:** a high-contrast theme that passes WCAG AAA contrast on the floor pages.
4. **Cheap hardware:** a perf budget on a throttled mid/low Android profile (4x CPU, slow 4G) for the floor pages; first input under 200 ms.
5. **Test:** unit test that no floor-page string is missing in Spanish (fails on a new English-only string); browser specs in Spanish, glove mode and glare mode at 390 and 800 (tablet).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need their `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
