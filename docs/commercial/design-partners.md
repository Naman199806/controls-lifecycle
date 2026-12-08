# Design-partner program

Buyers trust a plant like theirs that already runs Racklore. Each design partner's pilot becomes proof the next plant
can check: a one-page story built only from results the plant confirmed, and a reference call the founder arranges.
The terms below are shown in the app (Settings > References, and on the plan page) from
`services/api/src/api/routes/references.py` (`PROGRAM_GIVE`, `PROGRAM_ASK`, `PROGRAM_PROMISES`); a test keeps the two
word for word the same.

## What you get

- A free 30-day pilot on one line.
- A discounted first year if you go ahead, written on the order form.
- A direct line to the founder during the pilot and the first year.

The pilot length comes from the price book (`rules.pricing.PRICE_BOOK.pilot_days`, see `pricing.md`). The size of the
first-year discount is agreed per design partner and written on the order form (brief 115's quote); it is not a list
price.

## What we ask in return

- Feedback during the pilot: what works, what does not, what is missing.
- A reference call now and then, arranged by the founder, at most as often as you set.
- A one-page story from your confirmed pilot results, anonymised unless you choose otherwise.

## What we promise

- Nothing is published until a person at your plant approves it with their name.
- Every number in the story comes from a result your plant confirmed.
- You can withdraw the story at any time; it is removed everywhere.
- Prospects never get your contact details; the founder sets up each call with you first.

## How a story is made

1. **The pilot ends** (plan status `ended`, brief 115). Only then can a story be drafted.
2. **Draft** (`POST /plans/{id}/reference-story`). The story's numbers are read from the plan's confirmed facts:
   pilot results a person confirmed (brief 107, `pilot_result.confirmed_at`), success criteria a person confirmed
   (brief 115, `pilot_criteria.confirmed_at`) and the pilot length from the plan's dates. Each keeps its source and
   evidence ids. The AI (`ai.features.case_study`) only words the title, the problem and what was found from those
   facts; it never sees the plant's name and never writes a quote. A fixed check drops any AI draft with a number no
   cited confirmed fact carries, a quotation, a name or a safety claim; the draft then uses a plain fixed template.
3. **The plant edits** the words, adds a quote in its own words with who said it (a role), and chooses **named**
   (the company name it wants shown) or **anonymised** (a label such as "Tier 1 automotive supplier, Ohio").
4. **Plant review** (`/submit`). A fixed rule (`store.references.unbacked_numbers`) refuses any number in the title,
   problem, found or quote that is not in a confirmed fact. The same rule runs again at approval.
5. **Approval** (`/approve`) by a person at the plant, with their name. The database refuses an approved story
   without an approver, a date, and a name or label to show.
6. **Published**: `GET /public/references` lists approved stories only, newest first. It never shows the approver,
   the plant (unless named), the evidence ids or the contact for calls.
7. **Withdrawal** (`/withdraw`) at any time removes the story from `GET /public/references` at once. The Customers
   page (`apps/landing/customers.html`) is re-rendered from that list (see below), and the founder takes the story out
   of any deck or email the same day.

## Refreshing the Customers page

`apps/landing/customers.html` is a static page. Its stories sit between `<!-- references:start -->` and
`<!-- references:end -->` and are rendered by `api.routes.references.write_customers_page` from the public list:

    py -3.12 -c "import json,urllib.request,pathlib; from api.routes.references import PublicReferencesOut, write_customers_page; p=pathlib.Path('apps/landing/customers.html'); d=PublicReferencesOut(**json.load(urllib.request.urlopen('https://controls-lifecycle-api-staging.onrender.com/public/references'))); p.write_text(write_customers_page(p.read_text(encoding='utf-8'), d.stories), encoding='utf-8')"

Run it after every approval and every withdrawal, then deploy the landing page. Until a live loader script is added
(see the brief 119 PR's integration notes), this is the step that makes a withdrawal disappear from the page.

## Reference calls

- **The plant agrees** in Settings > References: who can be called (name, role, optional email), who gave consent
  (a name; the time is recorded), availability and how many calls a quarter at most. It can pause or withdraw at
  any time. Stories of a company with an active agreement show "Reference call available".
- **A prospect asks** on the Customers page with the `reference-call` form (a Netlify form, like the waitlist). The
  request goes to the founder's form inbox, never to the plant.
- **The founder** checks the agreement and the limit, asks the plant first, then introduces the two. The plant's
  contact details are never on a public page or in an API response a prospect can reach.

## No invented customers

Every story on the site or in a deck comes from this flow: an ended pilot, confirmed results and a named approver.
No sample, placeholder or composite stories, logos or testimonials anywhere. The Customers page says plainly when
there are none yet.
