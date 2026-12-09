# The pilot clock and the IT review (brief 116)

The buyer panel rerun (Dec 8 2026): 18 of 20 plants would consider the free pilot, but "the IT/OT review would eat
the 30-day pilot". So the clock does not start until IT has said yes.

## Pilot stages

    proposed -> IT review -> active (30 days) -> results (from day 25) -> decision

| Stage | When | Clock |
|---|---|---|
| Proposed | the pilot exists, the pack has not been sent | none |
| IT review | the pack link is out, questions may be open; also after a decline, until the plant re-sends | none |
| Active | IT approved (or the plant said no review is needed); day 1 = that day | day n of 30, days left |
| Results | from day 25: the one-page results report for the budget holder | days left |
| Decision | after day 30 (or the plan is ended): decide; a paid plan starts the next budget year | 0 |

`rules.pricing.pilot_clock(plan_status, review_status, clock_start, today, fiscal_year_start_month)` is the one
place that decides the stage, the day, the days left, the day-25 report date and the budget year a paid plan
would start. Fixed rules, no AI. `GET /plans/{id}/clock` returns it; the plan page shows it.

Pilots started before brief 116 (no review recorded) keep their own dates as their clock.

## The reviewer's link

1. The plant admin opens Settings > Plan and clicks **Send to IT** (optionally the reviewer's name and email).
   The pilot is held (proposed, no clock) and the app shows a link: `/it-review/<token>`. The admin sends it to
   their IT reviewer however they like (we do not send email).
2. The link needs no login. It shows the security pack (data flow, read-only proof, what is stored where,
   on-site and air-gapped options, sub-processors, export and deletion, each pointing at its document in
   `docs/security/`), the permissions we ask for per source with what we never do, and a checklist.
3. The reviewer asks questions on the page. The plant admin sees every question in the app and answers, with
   links to the documents that answer it. Every question and answer is kept.
4. The reviewer ticks the checklist and **approves with their name** (the clock starts that day), or declines
   with a reason (no clock; the admin answers and sends a new link).

The token is `<review id>.<expiry>.<HMAC-SHA256>`. The HMAC covers the review id, the expiry and a nonce stored on
the review, keyed by `IT_REVIEW_LINK_SECRET` (falls back to `EXPORT_LINK_SECRET`, then `SUPABASE_JWT_SECRET`; a
fixed key only in dev/test). Links last 14 days by default (1 to 30). A new link or **Stop link** changes the
nonce, so older links fail with 403; an expired link fails with 410. After a decision the link still shows the
outcome until it expires, but takes no more questions or decisions.

**No review needed.** If the plant says IT does not need to review, the admin records that with their name; it is
kept as an approved review marked "not needed", and the clock starts at once.

## Read-only permissions shown to the reviewer

| Source | We ask for | We never |
|---|---|---|
| File upload | files a person uploads, or a read-only share the collector watches | move, change or delete a file; connect to the device it came from |
| OPC UA | a read-only user: read, browse, subscribe | write a value; call a method; run with a user that could write |
| SQL database | a read-only login and an allow-list of SELECT statements | run anything but an allow-listed SELECT; commit a transaction |
| Historian (PI Web API, Canary) | a read token or read-only identity | write or annotate a value; send anything but GET |

The proof for each is in `docs/security/read-only.md` (code and tests).

## Where it lives

- Rules: `packages/rules/src/rules/pricing.py` (`pilot_clock`, `price_list`, `PriceBook.plant_cap_public`).
- Store: `packages/store/src/store/it_review.py`, `plans.hold_clock` / `plans.start_clock`; tables `it_review`,
  `it_review_question` (`db/migrations/0048_it_review.sql`, RLS per tenant).
- API: `services/api/src/api/routes/it_review.py`.
- Web: Settings > Plan (`apps/web/features/plans/`), the public page `apps/web/app/it-review/[token]/`.
