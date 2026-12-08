# Free pilot agreement: plain-language outline

> **Not legal advice.** This is an outline of what a pilot agreement should cover, written so both
> sides can agree the substance quickly. It is **not a contract**. A lawyer must review and draft
> the final agreement for the jurisdictions involved before anyone signs.

## 1. Parties and contacts

- The plant (legal entity, site address) and Racklore (legal entity).
- Named contacts on each side: executive sponsor, pilot lead, IT / OT security contact.
- The named Racklore people who can access pilot data.

## 2. Scope

- What the pilot covers: the plant area, lines and machines named in the pilot plan.
- What data the plant will provide: the files listed in `data-request.md`, nothing else.
- What Racklore provides: access to the hosted service for the plant's named users, onboarding
  help, the risk report and a results readout.
- **Read-only:** Racklore will not connect to, or change, any plant system (PLCs, machines, MES,
  CMMS). The plant exports files; Racklore reads them.
- The pilot's results are information for planning. They are not an instruction to buy, install
  or change any part, and compatibility answers must be checked against their cited sources.

## 3. Duration and cost

- 30 days from kickoff (or the one-week guided pilot in `guided-pilot.md`), extendable in writing.
- **Free of charge.** No obligation to buy at the end.
- Either side may end the pilot early with written notice (we suggest 5 business days).

## 4. Data use

- The plant owns its data. Racklore uses it **only to run the pilot** for the plant.
- No selling or sharing of data. Only the subprocessors listed in `security-overview.md`
  (Supabase, Render, Netlify, OpenAI) handle it, to run the service. Racklore gives notice before
  adding or changing one.
- **No AI training** on plant data, by Racklore or by the AI provider.
- **AI on or off:** the plant chooses at kickoff. If on, AI only proposes; a person confirms.
- No personal data is needed. The plant strips it before sending (`data-request.md`, section 7);
  any received by mistake is deleted on request.
- Whether Racklore may use **anonymised, aggregated** learnings (for example, "how often a part
  family was end of life") must be agreed explicitly, or excluded. Default: excluded.

## 5. Confidentiality

- Both sides keep the other's confidential information confidential: plant files, PLC logic, OEM
  manuals, results; Racklore's software and pricing.
- No publicity (logos, case studies, quotes) without written permission.
- The obligation survives the end of the pilot (we suggest 3 years).

## 6. Security

- Racklore applies the controls described in `security-overview.md`, and does not claim
  certifications it does not hold (SOC 2 is planned, not held).
- **Incident notice:** Racklore tells the plant's security contact about any incident affecting
  plant data within an agreed window (we propose 72 hours from discovery).

## 7. Deletion at the end

- At the end of the pilot, or on request at any time: Racklore returns the data if asked, then
  deletes all plant data within **10 business days** and confirms in writing.
- Backups expire on the hosting provider's schedule; Racklore states the date the last one expires.

## 8. Liability and warranty

- The service is provided "as is" for evaluation. Each side's liability is limited (amount and
  exclusions to be set by the lawyers).
- Nothing in the pilot changes who is responsible for safe operation and maintenance of the plant.

## 9. What happens next

- At day 30: expand to a paid agreement, extend the pilot, or stop (with deletion as in section 7).
- Any paid agreement is a separate contract.

## Open points for the lawyers

- Governing law and venue.
- Whether a data processing agreement (DPA) is needed, and its form.
- Liability caps and insurance.
- Export-control or sector rules that apply to the plant's files.
