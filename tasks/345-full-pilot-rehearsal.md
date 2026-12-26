# 345 Full pilot rehearsal

Starts last. One run of everything a first plant will do, from nothing, on a simulated plant. It finds what breaks before a customer does. It proves the software and the steps, not a real plant: say so in the report.

1. The plant: plantsim with 14 machines over OPC UA and MQTT, a storeroom list, a scanned manual, no floor plan, a proxy that re-signs HTTPS, wrong spellings, one PLC that goes away, one clock 7 minutes off.
2. The run follows `docs/pilot/` word for word: company and people with jobs, IT review pack, installer on the Windows runner (337), connection and approved map, files (329), drafted layout (343), areas and 3D, a shift with scripted stops, a fix from the map (344), handover, the weekly review, a collector update, and a person leaving.
3. Every number shown at the end (counts, downtime, OEE, the constraint) equals what plantsim knows it did, or is shown as a gap.
4. Time each step for each role and count clicks. Record it beside the numbers of 325 and 329.
5. Fix what is small. For the rest write a list with severity, the file, and which step it stops. Fix the guide wherever it was wrong.
6. The run is a workflow, weekly and by hand, under 60 minutes, with pictures of each step kept as artifacts.
7. `docs/pilot/go-no-go.md`: one page with what must be true before the first plant, each line linked to its proof or marked open, including what only the founder can do (release keys, code-signing certificate, hosting, a real tablet, a reviewer for the Spanish text).

Owns: `tests/rehearsal`, its workflow, `docs/pilot`, and small fixes anywhere, each in its own commit.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.

## Added Dec 26
- Include what came after this was written: "See in 3D" and "Before you publish" (353), belts (351), real machine sizes (352), "might be this page" in the manuals (356), the number check on the assistant (354).
- Three drops of the link in the live part: one short, one longer than the server's queue, and one where the link is lost again before the collector has caught up, once with the collector's PC under full load. Every lost reading must be inside a shown gap. Two bugs of this kind were found on Dec 25 and 26 by slow runners, not by a plan.
- GitHub's Windows runner is sometimes lost during the lifecycle test (issue #409, cause unknown). Use the rig's heartbeat (`RIG_HEARTBEAT`) and keep the Windows part in its own job, so the rest of the rehearsal still reports.
- Not included on purpose: 341 (motion), 342 (plant to machine), 346 (areas in lists). They are being built at the same time.
