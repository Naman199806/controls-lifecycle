# Design-partner letter of intent: template (brief 135)

> **This template needs a lawyer's review before first use.** It was written by the product team in plain words, not
> by counsel. Do not send it to a plant until a lawyer qualified in the relevant jurisdiction has reviewed the wording
> below, the footer, and how signed copies are kept. Record the review (who, when, what changed) at the end of this
> file, and change `packages/reports/src/reports/loi.py` to match.

## What it is

A one-page, **non-binding** letter of intent the founder prepares after a good call with a plant. It records what both
sides intend for a free pilot on one line. It is not a contract, creates no obligation to buy, and the plant can stop
the pilot at any time. Investors ask for signed LOIs; the founder's view shows the count for the deck ("3 signed LOIs").

## Where the wording lives

The wording is code, so the PDF, the Word file and the plant's link page can never disagree:
`packages/reports/src/reports/loi.py` (`loi_sections`). The PDF is one Letter-size page; very long names shrink the
type until it fits. The Word file is the same text so the plant's counsel can mark it up.

## The letter, section by section

1. **Letter of intent: design-partner pilot.** Between *{plant}* ("the plant") and Racklore. Date (the day it was
   marked sent). "This letter records what both sides intend. It is not a contract and creates no obligation to buy."
2. **The pilot.** "The plant intends to run a free *{30}*-day pilot of Racklore on one line: *{line}*. The pilot starts
   on *{date}*."
3. **How we will judge it.** The criteria picked from a fixed list, each with a target:
   - Time to fix a stop falls by at least *{n}*%
   - Repeat stops on the line fall by at least *{n}*%
   - At least *{n}* discontinued parts found on the line
   - OEE on the line rises by at least *{n}* points

   With none picked: "The plant and Racklore will agree the success criteria before the pilot starts."
4. **After the pilot.** "If the criteria are met, the plant intends to consider a paid plan at the published price of
   *{$6,000}* a year for the line. There is no obligation to buy, and the plant can stop the pilot at any time." The
   price defaults to the published price for one line in `rules.pricing.PRICE_BOOK`; the founder can change it per
   letter.
5. **What Racklore provides.**
   - Read-only setup: Racklore reads exports and data and never writes to a PLC, MES or CMMS.
   - The security pack for the plant's IT and OT review, before any data moves.
   - A weekly check-in with the plant contact during the pilot.
   - Data export and deletion at the end of the pilot: the plant gets its data back and we delete our copy.
6. **Signatures.** Two blocks: for the plant (the contact's name and title) and for Racklore (the founder, from
   `LOI_FOUNDER_NAME`), each with a signature line and a date line.

**Footer on every page:** "Non-binding letter of intent. Not a contract. Review with your counsel."

## Questions for counsel

- Is "intends to" language enough to keep the letter non-binding where the plant is? Should it add an explicit
  "neither party is bound" clause, governing law, or confidentiality?
- Does the data export and deletion promise need a time limit (for example, "within 30 days of the pilot's end")?
- Is a reference to a signed copy kept outside Racklore (`signed_file_ref`) enough as a record?
- Is the plant contact the right signer, or should it be someone with purchasing authority even for a non-binding
  letter?

## How it is used

- The founder (platform admin) prepares the draft in **Admin › Design partners**, downloads the PDF, and marks it sent.
  Marking it sent makes a signed, expiring link (60 days) where the plant reads the letter and downloads the PDF or Word
  file without logging in, and prepares the email text. **Racklore never sends the email**: the founder copies the
  text into their own email and attaches the PDF.
- After 7 days in "sent" the founder's view says to follow up. Again, nothing is sent automatically.
- When the plant signs, the founder records where the signed copy is kept and the date. Declined and expired letters
  stop their link.
- Letters live in the `design_partner_loi` table (migration 0061): platform admins only, no plant user can read it.

## Review record

| Date | Reviewer | Outcome |
|---|---|---|
| — | — | Not reviewed yet. Do not use. |
