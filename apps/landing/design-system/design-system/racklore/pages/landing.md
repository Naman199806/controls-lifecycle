# Landing page override (brief 62)

Overrides `../MASTER.md` for `apps/landing`. MASTER.md is the raw skill output for
"industrial IoT manufacturing platform"; these Racklore rules win where they differ.

| Topic | Skill output (MASTER) | Used on the landing page |
|---|---|---|
| Pattern | Real-Time / Operations landing | Kept: dark hero with a product preview, key facts strip, how it works, CTA. Preview is labelled "Demo data" (never "live"), has a pause button, stops offscreen and when the tab is hidden, and shows a static final state under reduced motion or without JS. |
| Style | Glassmorphism | Rejected. Flat control-room surfaces, 1px borders, blueprint grid texture in dark sections, no backdrop blur. |
| Colours | Slate + green CTA | Racklore tokens from `apps/web/app/globals.css`: signal amber `#e8890c` for the primary CTA and highlights, lifecycle colours for meaning (Active green, Active Mature blue, End of Life amber, Discontinued red). Dark surfaces `#0a0f16` / `#0f1720`. AA text variants of the lifecycle colours on light backgrounds. |
| Type | Plus Jakarta Sans | From `--domain typography "geometric grotesk display mono"`: Space Grotesk (display) + Inter (body) + JetBrains Mono (catalog numbers, labels). Self-hosted, subset to Latin basics, `font-display: swap`. |
| Motion | - | Hover/press 160-220 ms, section reveal 600 ms via IntersectionObserver, hero loop 11 s with rAF. All off under `prefers-reduced-motion`. |
| Icons | Heroicons/Lucide | Inline SVG sprite in a Lucide-like 1.75 stroke style. No emoji. |
