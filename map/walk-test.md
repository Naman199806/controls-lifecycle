# Walk test: the six cold-walk questions, answered

Walked at commit `4e71a511` by the agent that built the map, not by a stranger: a person who has never seen the repo should repeat it.
Token counts are characters divided by four.

| # | Question | Answer | Files opened |
|---|---|---|---|
| 1 | Open the subject's entry file. Is the map one hop away? | Yes. The root file has the row "Find what a change hits" pointing at `map/AGENTS.md`. | `AGENTS.md` |
| 2 | Can `map/AGENTS.md` say what the colliding names mean without opening a card? | Yes, in one line: the Handover tab is the `shift` route, Alert is not Alarm, asset = machine = equipment, stop = `downtime_event`. The full table is one click away. | `map/AGENTS.md`, `map/CONTEXT.md` |
| 3 | Does one object card cite source, state the why and give a first-order waterfall? | Yes. `stop.md` cites `0019_production_events.sql:67`, `rules/kpi.py:74` and more, says why one shape serves three sources, and lists Hits (OEE, loss tree, weekly review, fault matching) and Does not hit (stored readings). | `map/objects/live-data/_index.md`, `map/objects/live-data/stop.md` |
| 4 | From `effects/CONTEXT.md`, can it name what a stated change hits and does not hit? | Yes. Change: "the signal map or a role". The row sends you to `signal-map.md`, which hits stops, counts and the collector's local file format, and does not hit rows already stored. | `map/effects/CONTEXT.md`, `map/objects/live-data/signal-map.md` |
| 5 | Does a `See` link land on source, not another essay? | Yes. `stop.md` ends at `db/migrations/0019_production_events.sql`; `signal-map.md` ends at `services/collector/src/collector/mapping/signal_map.py`. Only `connection.md` also links a process card, which is allowed (one as-built page). | `map/objects/live-data/stop.md` |
| 6 | Do the entry file, a hub and one card stay under about 8,000 tokens? | Yes. Root `AGENTS.md` + `map/AGENTS.md` + `effects/CONTEXT.md` + `stop.md` is about 2,900 tokens. The largest card (`person-and-role.md`) is about 600. | all four |

## The other check questions from the skill
- Where do I go to understand a name that means two things? `map/CONTEXT.md`, then the card (`handover.md`).
- What does a folder promise? Open its `CONTEXT.md`, for example `services/collector/CONTEXT.md`: reads, does, writes, may import, checked by.
- What points into the repo from outside? `map/effects/CONTEXT.md`, section "What points into the repo from outside".

## Known gaps
- The public API v1 and webhooks (brief 296) are not mapped as a noun yet.
- `packages/reports` has no CI job of its own; recorded in its `CONTEXT.md`.
- Only 22 nouns and 5 verbs are carded. Other clusters (spares, lifecycle, CAD) are not mapped; add them with the same template.
