# 197 A complete record for every machine

Why: the machine page shows stops, history and PM, but not the things a tech needs at 3 a.m.: nameplate, manuals, fault codes, PLC program, wiring, who to call. And nobody can see what is missing.

Own: `features/machines/**`, `features/manuals/**` only for linking, a new `features/machine-record/**`, API for machine fields/attachments if missing, browser specs under your own names. Agents for 195, 200, 201, 196, 198, 199 run in parallel: stay in your files.

1. **Record tab** on each machine with sections: Nameplate (vendor, model, catalog, serial, year, voltage, PLC/controller and firmware), Documents (manuals, drawings, wiring, PLC program backup reference; upload or link, never parsed by AI for verdicts), Fault codes (code, meaning, usual fix, source cited), PM plan (link to existing PM), Spares (link to 198's list), Contacts (OEM, integrator, internal owner from 195), Notes.
2. **Completeness:** a score per machine and per line ("Filler: 6 of 9") with a "What's missing" list, each item one click to fill. Criticality A machines first.
3. **Fill it fast:** photo of the nameplate with fields typed by the user (AI may propose text from the photo, user confirms; never auto-saves); import fault codes from CSV; copy record from an identical machine.
4. **Changes logged:** who changed what, when; firmware or PLC program changes show in "What changed" (existing module).
5. Read-only toward plant systems; nothing pulled from PLCs here.
6. Tests first: unit tests for completeness rules; browser specs for record edit, missing list, copy from twin, phone 390px.

Done means: web tests, tsc, lint, touched Python tests, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
