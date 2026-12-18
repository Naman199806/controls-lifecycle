# 268 Every error has a way out

Why: when the API is slow, down or refuses, pages show blank areas, spinners forever or raw errors. A person should always know what happened and what to do.

Own: `components/ui/error-notice.tsx`, `lib/api/**` error handling, `app/**/error.tsx` boundaries, and new `tests/browser/specs/failure-modes.spec.ts`.

1. **Inject failures** in mock mode per route (500, timeout, offline, 403, 404, empty list) for the 30 most-used pages. Each must show a plain message, a Retry, and the next step (NextStep). No infinite spinner, no blank card, no stack trace.
2. **Error boundaries** per route group, so one broken card doesn't blank the page.
3. **Writes:** a failed save keeps what the person typed and says why (the 252 form kit), and never loses a draft.
4. **Session expiry** mid-task returns to the same page after sign-in, with the draft intact.
5. **Fix each gap found**; the spec covers all 30 pages.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
