# Landing page override (briefs 62, 68 and 76)

Overrides `../MASTER.md` for `apps/landing`. MASTER.md is the raw skill output for
"industrial IoT manufacturing platform"; these Racklore rules win where they differ.

| Topic | Skill output (MASTER) | Used on the landing page |
|---|---|---|
| Pattern | Real-Time / Operations landing | Kept: dark hero with a product preview, key facts strip, how it works, CTA. Preview is labelled "Demo data" (never "live"), has a pause button, stops offscreen and when the tab is hidden, and shows a static final state under reduced motion or without JS. |
| Style | Glassmorphism | Rejected. Flat control-room surfaces, 1px borders, blueprint grid texture in dark sections, no backdrop blur. |
| Colours | Slate + green CTA | Racklore tokens from `apps/web/app/globals.css`: signal amber `#e8890c` for the primary CTA and highlights, lifecycle colours for meaning (Active green, Active Mature blue, End of Life amber, Discontinued red). Dark surfaces `#0a0f16` / `#0f1720`. AA text variants of the lifecycle colours on light backgrounds. |
| Type | Plus Jakarta Sans | From `--domain typography "geometric grotesk display mono"`: Space Grotesk (display) + Inter (body) + JetBrains Mono (catalog numbers, labels). Self-hosted, subset to Latin basics, `font-display: swap`. |
| Motion | - | Hover/press 160-220 ms, section reveal 600 ms via IntersectionObserver, hero loop 15.2 s with rAF (two scenes). All off under `prefers-reduced-motion`. |
| Icons | Heroicons/Lucide | Inline SVG sprite in a Lucide-like 1.75 stroke style. No emoji. |
| Hero scenes (brief 68) | `"carousel auto rotate pause" --domain ux`: auto-rotating content needs user control | The console cycles two scenes on one 15.2 s loop: the PLC rack scan, then a plant asset list (Atlas Copco GA37, FANUC R-2000iC, Haas Automation VF-2, a torque tool, a gauge) getting status pills. Scene buttons ("PLC rack", "Plant assets", 40 px, `aria-pressed`) switch by hand, also when paused or under reduced motion, where each scene shows its final state and nothing moves on its own. Both scenes share one grid cell so switching never shifts layout. Without JS only the rack shows. |
| Hero scene 3 (brief 76) | `"pareto chart downtime" --domain chart`: show values as text, never colour alone | Third scene "Line losses" (the loop is now 22.8 s): a 30-day downtime Pareto for a demo line (bars grow largest first, each with its minutes as text), the top cause highlighted in signal amber, then a proposed fix card labelled "AI suggestion · needs review" and "Coming soon" with cost, minutes recovered, cost per minute and payback. The payback is plain arithmetic on the numbers shown (a test checks it). Under 480 px the scene buttons drop their icons so all three fit on one line. |
| Capabilities (brief 76) | `"feature cards coming soon badge" --domain ux`: badges stay on one line | Six cards in a 3-column grid (auto-fit below 1024 px). The two that are not shipped (proposals with ROI, parts and sensor sourcing) use a dashed, sunken card and a mono "Coming soon" badge; text stays full contrast so they stay readable. |
