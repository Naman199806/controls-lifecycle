# Pricing

## The price book (one place)

`packages/rules/src/rules/pricing.py`, the `PRICE_BOOK` block at the top. Every price the API, the PDFs and
the web app show comes from it. Change a number there and everything follows; three tests then point at the
copies that must change with it:

- `apps/landing/tests/test_commercial_pages.py` checks the landing pages' prices against `PRICE_BOOK`.
- `apps/web/features/plans/logic.test.ts` checks the web app's offline sample against `PRICE_BOOK`.
- `packages/rules/tests/test_pricing.py` pins the current numbers (update the expected values on purpose).

| Setting | Now | Why |
|---|---|---|
| `first_line` | $6,000 a year | The buyer panel (Dec 2026) called $5,000 a bargain and $9,000 getting expensive. |
| `extra_line` | $3,000 a year | Each extra line is cheaper; a second line takes a plant to $9,000. |
| `plant_cap` | $12,000 a year | The ceiling of the acceptable range; reached at 3 lines. |
| `pilot_days` | 30 | One month of results on one line. |
| `pilot_results_day` | 25 | The results PDF lands before the pilot ends, so the budget holder sees it in time. |
| `quote_valid_days` | 60 | Long enough for a purchase-order cycle. |

Status: **to test with design partners.** The note travels into every quote PDF.

## The math (`rules.pricing`)

    line price(n)   = first_line + (n - 1) x extra_line
    plant price(n)  = min(line price(n), plant_cap)
    recommended     = plant when line price(n) > plant_cap, else line
    quote start     = first day of the next budget year, strictly after the quote date (month set per plant)
    quote end       = start + 1 year - 1 day          (29 Feb starts end on 28 Feb)
    valid until     = quote date + 60 days
    pilot           = day 1 .. day 30, results on day 25, $0, one line

A quote start can be set by hand, never before the quote date and at most 18 months ahead.

## What every price says, in this order

1. "First line free for 30 days."
2. The per-line price, with the plant cap.
3. "Works alongside your CMMS: we read from it and never write back."

`rules.pricing.messaging()` returns these lines; the API's `/pricing` and `/plants/{id}/plan`, the quote PDF and
the web page use them. The landing pricing page leads with the same words (a test checks the order).
