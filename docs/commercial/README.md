# Commercial path (brief 115)

How a plant goes from "never heard of us" to a signed order, without us taking a payment in the product.

| Step | Where | What decides |
|---|---|---|
| 1. Free pilot on one line, 30 days | Settings > Plan, `POST /plants/{id}/pilot` | `rules.pricing.plan_price("pilot", 1)` = $0 |
| 1b. IT review before the clock starts (brief 116) | Settings > Plan, `POST /plans/{id}/it-review/send`, the public `/it-review/<token>` page | the IT reviewer approves with their name (or the plant says no review is needed); `rules.pricing.pilot_clock` |
| 2. 2 or 3 success criteria agreed on day 1 | same form | `rules.pricing.CRITERIA` (fixed list), `check_criteria` |
| 3. Evidence fills in | brief 107's tracker or a person, `POST /plans/{id}/criteria/{key}/evidence` | `suggest_met` (fixed comparison) |
| 4. A person confirms each criterion | `POST /plans/{id}/criteria/{key}/confirm` | the person; who and when are kept |
| 5. Day 25: one-page results PDF for the budget holder | `GET /plans/{id}/results.pdf` | `pilot_summary` headline (fixed templates) |
| 6. Quote for the next budget year, valid 60 days | `POST /plans/{id}/quotes`, `GET /quotes/{id}/pdf` | `build_quote`, `budget_year_start`, `term_end` |
| 7. Order form to sign, signer recorded | `GET /quotes/{id}/order-form.pdf`, `POST /quotes/{id}/sign` | a person enters who signed and when |

- [pricing.md](pricing.md): the price book, how to change it, what every price must say.
- [pilot-criteria.md](pilot-criteria.md): the success criteria and how evidence and confirmation work.
- [integrator-program.md](integrator-program.md): referrals, the co-branded report, the integrator page.
- [security-and-continuity.md](security-and-continuity.md): the security pack and "what if Racklore goes away".
- [it-review.md](it-review.md): the pilot clock and the IT reviewer's signed link (brief 116).

No payment processing anywhere: no card, bank or payment fields in the app, the API, the PDFs or the landing
pages (tests check the OpenAPI document, the order form and every landing page). We invoice on the plant's
purchase-order terms outside the product.
