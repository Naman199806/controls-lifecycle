# 175 Find anything in two keystrokes

Why: plants have hundreds of machines, faults, parts and work orders. Today you find them by clicking through Plant > Line > Machine. A tech at a stopped machine needs it now.

Own: the existing command palette / search (find it: "Go to…" in the sidebar, `Ctrl K` in the header), `components/shell/breadcrumbs*`, a new `features/search/**`, browser specs under your own names.

1. One search (Ctrl K and the sidebar "Go to…" open the same thing) over lines, machines, HMI screens, fault codes and alarm texts, part and catalog numbers (use `normalize_catalog_number` rules on the web side's equivalent), open work orders and stops, pages. Grouped results, keyboard navigation, the machine's line shown next to it.
2. Recent items (last 8 opened) shown before typing; pinned lines for the user.
3. Breadcrumbs on every detail page: Plant > Line > Machine > (tab), each clickable; "Back to my line" where the line is known.
4. A "?" shortcut sheet: Ctrl K, g h (home), g l (my line), g w (work), / (search in a list).
5. Sample data: searches the mock data; online: an integration note listing the API endpoint it needs if none exists (do not add API routes).
6. Tests first: specs for search by fault code, by part number, by machine; recent items; breadcrumb navigation.

Done means: web tests, tsc, lint, your specs and `sidebar`, `tidy-navigation`, `navigation` pass (`--workers=1`). Normal PR. Report under 200 words.
