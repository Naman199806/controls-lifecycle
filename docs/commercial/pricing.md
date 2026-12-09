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
| `plant_cap` | $12,000 a year | The ceiling of the acceptable range; reached at 3 lines. Offered from the pilot results only (brief 116). |
| `plant_cap_public` | `False` | Brief 116: next to $6,000 a line, a public $12,000 cap read as too expensive. Set `True` to show it again. |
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
    pilot           = day 1 .. day 30, results on day 25, $0, one line; day 1 = the day IT approves (brief 116)

A quote start can be set by hand, never before the quote date and at most 18 months ahead.

## What every price says, in this order

1. "First line free for 30 days."
2. "Then first line $6,000 a year, each extra line $3,000; plant pricing after your pilot." (No plant cap before
   a pilot; `plant_cap_public` brings it back.)
3. "Works alongside your CMMS: we read from it and never write back."

`rules.pricing.messaging()` returns these lines; the API's `/pricing` and `/plants/{id}/plan`, the quote PDF and
the web page use them. The landing pricing page leads with the same words (a test checks the order).

## Plant pricing after the pilot (brief 116)

The December 2026 buyer panel rerun found nobody rejects $6,000 for the first line, but the public $12,000 plant
cap read as expensive next to it. So the cap is not shown before a pilot ends:

- `messaging()` says "plant pricing after your pilot"; the landing pricing page and the in-app price list
  (`rules.pricing.price_list(lines, pilot_over=False)`) show the free pilot and the per-line price only.
- Once a plant's pilot is over (`pilot_clock` stage `decision`), the plan page shows the plant plan too, and the
  quote made from the pilot results can be a plant plan. Every quote carries `per_line_amount` and `plant_amount`
  and a note that puts them side by side: "Plant plan: $12,000 a year for every line. Per line, these 5 lines
  would be $18,000 a year." A per-line quote for lines where the plant plan is cheaper says so.
