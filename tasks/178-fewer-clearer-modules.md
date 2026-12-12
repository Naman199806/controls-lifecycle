# 178 Fewer, clearer modules

Why: the app has grown to about 90 feature folders and 30 top-level routes. A plant manager, a maintenance tech or a line owner sees too many choices and cannot tell which page does what, or which of two similar pages to use (Alerts / Notifications / What changed; PM / PM audit; Shift / Daily meeting; Reports / Results).

Own: `components/shell/nav-items.ts` and its tests, the sidebar and "More" menus (`components/ui/section-nav*`), page headers' one-line purpose text, a new `docs/module-map.md`. Do not delete features; do not change their logic.

1. Write `docs/module-map.md`: every route and line tab, its job in one line, who uses it (manager / maintenance / line owner / admin), and a verdict: keep in the main nav, move to "More tools", or merge into another page (name it).
2. Main sidebar: at most 6 sections in plain words (for example Today, My line, Fix, Improve, Parts, Data & setup) with at most 6 items each; everything else in a "More tools" section, collapsed by default, still searchable.
3. Line "More" menu: same rule; the most used 6 tabs visible, the rest under More, grouped.
4. Every page header gets one line saying what the page is for and who it is for.
5. Duplicates: where two pages do the same job, keep one in the nav and make the other a redirect to it (keep the old URL working). List each in the PR.
6. Tests first: nav-items unit tests (section and item caps, every route reachable from the nav or More tools, old URLs redirect).

Done means: web tests, tsc, lint, `sidebar`, `tidy-navigation`, `navigation`, `ui-regressions` pass (`--workers=1`). Normal PR. Report under 200 words.
