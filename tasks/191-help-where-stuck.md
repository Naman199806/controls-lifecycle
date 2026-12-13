# 191 Help where you are stuck

Why: people get stuck on a page and leave. Help must be on the page, short, and in plain words.

Own: a new `features/help/**` (content in `features/help/pages.ts`), a "?" button in the page header component (`components/ui/page-header*`), the search provider for help results (`features/search/**` add-a-source only), browser specs under your own names.

1. A "?" on every page header opens a side panel: what this page is for (one sentence), how to do the main thing (3 steps), the terms it uses (links to brief 174's glossary), and "Still stuck? Ask Racklore" (a mailto to the founder's support address from config; no form that sends on its own).
2. Content for the 20 most used pages (use `docs/module-map.md` for the list); other pages show the one-line purpose only.
3. Help results appear in Ctrl K search under "Help".
4. Keyboard: "?" opens the panel, Esc closes; screen reader friendly.
5. Tests first: unit test that every page in the module map has at least a purpose line; specs for opening help on two pages and a help search result.

Done means: web tests, tsc, lint, your specs and `find-anything` pass, one file at a time with `--workers=1`. Normal PR. Report under 200 words.
