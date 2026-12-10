# Pilot dress rehearsal (brief 139)

One synthetic plant, **Lakeside Bottling, Line 2** (invented), walked through the whole 30-day pilot on the real stack
before a real plant is. Run it before every pilot and after any change to imports, the pilot tracker, the plan clock
or the case study.

## Run it

**In CI / locally on Postgres, simulated clock** (checks everything, including the day-25 clock stage):

```sh
STORE_TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/fresh_db pytest tests/e2e/test_pilot_rehearsal.py -s
```

Use a fresh, empty database: the test applies every migration, then runs `scripts/rehearse_pilot.py` against
`api.main.create_app()` (every router, dev auth, RLS, `JOBS_MODE=inline`, local document storage). Only the routes'
"today" dependencies read the rehearsal's clock. `-s` prints the report. Without the variable, only the data checks run.

**Against the local stack or staging** (`infra/docker-compose.yml`, or the deployed API):

```sh
python scripts/rehearse_pilot.py --api http://localhost:8000
RACKLORE_API_KEY=... python scripts/rehearse_pilot.py --api https://<staging-api>   # or RACKLORE_API_TOKEN (user JWT)
```

- Credentials come only from the environment and are never printed. A dev stack (`APP_ENV=dev`) needs none.
- Use a **dedicated, fresh rehearsal tenant** each time. A second run in the same tenant adds the same machine names
  again, so the CMMS names match two machines and step 12 fails by design (the importer never guesses).
- The server's clock cannot be moved. The script shifts every date in the exports so that the 30 days are over and
  today is day 31. The pilot plan's clock starts when IT signs off (today), so step 17 (day-25 "results" stage) is
  `skip`, and the case study has no pilot-window data to show (only "faults solved"). Everything else is checked.
- Output: a pass / fail table, and `rehearsal-report.md` (`--report PATH` to choose where). Exit code 0 = all pass.

The script only calls the Racklore API. It never writes to a PLC, MES or CMMS.

## The plant (`data/rehearsal/`)

| File | What it is |
|---|---|
| `stops.json` | The ground truth: 26 unplanned stops (machine, fault code, start, minutes to running again), day 1 = 2027-01-04, the plant's cost of downtime |
| `cmms/maximo_wo_export_2027-01-04.csv` | Day-1 Maximo export, 30 days of history: mixed date formats (ISO and `12/10/2026 9:05 AM`), free-text notes, PM rows, 2 duplicated rows, asset numbers (`L2-FILLER`) not machine names |
| `cmms/maximo_wo_export_2027-01-28.csv` | Day-25 "last 30 days" export: overlaps the day-1 export, 1 duplicated row |
| `cmms/maximo_wo_export_2027-02-03.csv` | Final export, days 26-30 |
| `stop_log/line2_stops_…csv` | 60 days of stops from the line (unplanned + CIP and changeovers) |
| `plc/L2_Filler.L5X` | The filler's controller |
| `manuals/*.txt` | Two OEM manuals as text (pages split by form feed); the script renders them to PDF |
| `spares/lakeside_storeroom_2027-01-04.csv` | The storeroom list |

## The walk

IT review link sent (clock holds) → IT asks, admin answers → IT signs off (day 1) → line pilot started → L5X, manuals
(fault codes confirmed by a person), spares → day-one report from the messy export → a person confirms the CMMS machine
names once → CMMS export imported as exported → stop log → baseline → days 1-25: each stop opens an incident, troubleshoot
on the fault code, the answer's citations checked and the tech's verdict (one answer rejected, with what was wrong), the
fix logged → day-25 CMMS export → results stage → **tracker numbers vs the hand calculation below** → pilot report PDF
and plan results PDF → days 26-30 → final export, pilot ended → case study draft → sent: the plant's approval link opens.

## The hand calculation

Rules, as `rules.line_health` applies them today: a stop counts in a window when its work order opened in it; time to
repair = opened → closed; **MTTR** = mean of the repair times, in hours, 2 places, half up; **repeat stops** = number of
(machine, fault code) pairs seen 2 or more times in the window. Baseline = the 30 days before day 1 (2026-12-05 to
2027-01-03). Day-25 report = day 1 to day 25 (2027-01-04 to 2027-01-28).

**Baseline, 30 days before the pilot**

| WO | Machine | Code | Start | Minutes |
|---|---|---|---|---|
| WO-24101 | Filler | F201 | 2026-12-06 07:10 | 95 |
| WO-24108 | Capper | C22 | 2026-12-08 14:30 | 70 |
| WO-24115 | Filler | F201 | 2026-12-10 09:05 | 110 |
| WO-24121 | Labeler | L05 | 2026-12-12 22:40 | 55 |
| WO-24127 | Case Packer | CP31 | 2026-12-14 03:15 | 80 |
| WO-24130 | Filler | F310 | 2026-12-15 11:20 | 120 |
| WO-24136 | Capper | C22 | 2026-12-17 16:45 | 85 |
| WO-24142 | Palletizer | P08 | 2026-12-19 06:00 | 40 |
| WO-24150 | Filler | F201 | 2026-12-21 13:10 | 100 |
| WO-24157 | Labeler | L05 | 2026-12-23 08:30 | 65 |
| WO-24163 | Case Packer | CP31 | 2026-12-26 19:55 | 90 |
| WO-24170 | Capper | C14 | 2026-12-28 10:40 | 45 |
| WO-24176 | Filler | F201 | 2026-12-30 05:25 | 105 |
| WO-24182 | Capper | C22 | 2027-01-02 15:15 | 75 |

- 14 stops, 95 + 70 + 110 + 55 + 80 + 120 + 85 + 40 + 100 + 65 + 90 + 45 + 105 + 75 = **1135 minutes**.
- MTTR = 1135 / 14 = 81.07 minutes = 1.351 hours → **1.35 h**.
- Repeat stops: Filler F201 (4), Capper C22 (3), Labeler L05 (2), Case Packer CP31 (2) → **4**.
  (Filler F310, Palletizer P08, Capper C14 happened once.)

**Pilot, day 1 to day 25**

| WO | Machine | Code | Start | Minutes |
|---|---|---|---|---|
| WO-24190 | Filler | F201 | 2027-01-05 08:20 | 60 |
| WO-24196 | Capper | C22 | 2027-01-07 13:00 | 50 |
| WO-24203 | Labeler | L05 | 2027-01-09 21:35 | 40 |
| WO-24209 | Filler | F201 | 2027-01-12 06:50 | 45 |
| WO-24215 | Case Packer | CP31 | 2027-01-14 10:10 | 55 |
| WO-24220 | Palletizer | P08 | 2027-01-16 17:30 | 30 |
| WO-24226 | Filler | F310 | 2027-01-19 09:45 | 70 |
| WO-24233 | Capper | C14 | 2027-01-21 04:15 | 35 |
| WO-24238 | Labeler | L05 | 2027-01-23 12:00 | 35 |
| WO-24245 | Case Packer | CP31 | 2027-01-26 15:40 | 50 |

- 10 stops, 60 + 50 + 40 + 45 + 55 + 30 + 70 + 35 + 35 + 50 = **470 minutes**.
- MTTR = 470 / 10 = 47 minutes = 0.783 hours → **0.78 h**.
- Repeat stops: Filler F201 (2), Labeler L05 (2), Case Packer CP31 (2) → **3**. Capper C22 happened once: the clutch was
  replaced instead of adjusted.
- MTTR change, as the plan criterion's evidence records it: 1 − 0.78 / 1.35 = 0.422 → **42% lower**.

The day-25 tracker (`GET /pilots/{id}/tracker`), the pilot report PDF and the plan results PDF must show exactly these
numbers; `tests/e2e/test_pilot_rehearsal.py` fails otherwise.

Also checked by hand: the case study preview (brief 136, its own rule) shows **12 faults solved** in the pilot and a
**median** time to fix of 1.38 h → 0.75 h (medians of 82.5 and 45 minutes over all 14 and 12 repairs).

## Breaks the rehearsal found (December 2026)

1. **CMMS asset numbers never matched the line's machines.** The day-one report asks a person to confirm each CMMS
   name once (brief 118 machine aliases), but `/work-orders/import` ignored those answers: 24 of 24 work orders stayed
   unmatched and the pilot baseline was empty. Fixed in `store.work_orders.save_import`: a name the rules cannot match
   falls back to the names a person confirmed (method `alias`); a spelling confirmed for two machines stays unmatched.
2. **The pilot tracker's "now" counted the baseline.** "Now" was the 90 days ending today, so on day 25 it included
   the 30 days before the pilot: 24 stops, MTTR 1.11 h, 7 repeats instead of 10, 0.78 h, 3. Fixed in
   `api/routes/pilot.py`: "now" starts on the pilot's start date (at most the 90-day window).
3. **The baseline was 90 days, the goal's comparison is 30 against 30.** With "now" fixed, a 90-day baseline would
   compare 90 days of downtime with 25 and overstate the money saved. `BASELINE_DAYS = 30` in `api/routes/pilot.py`.
4. **The pilot report PDF said "1.4 → 0.8"** while the tracker and a hand check say 1.35 → 0.78, and its heading said
   both columns were "over 90 days". MTTR now prints to 2 places and the heading shows each window's dates.

## Still open

- **One definition of "repeat stop".** The goal doc says "same fault on the same machine within 14 days"; every report
  today counts (machine, fault) pairs seen 2+ times in the window. On this data the 14-day rule counts 6 repeat stops
  before day 1 (not 4), and the pilot count depends on two edges: Labeler L05 on Jan 9 and Jan 23 is exactly 14 days
  apart, and Filler F201 on Jan 5 and Capper C22 on Jan 7 repeat stops from before day 1. Brief 140 settles it.
- **Mean vs median.** The tracker shows mean MTTR (1.35 → 0.78); the case study shows median time to fix
  (1.38 → 0.75). Both are right by their own rule; brief 140 picks one.
- **Confirming an alias does not re-match work orders already stored.** Settle the names on the day-one report before
  importing the CMMS export (the rehearsal does), or import it again afterwards (rows upsert, nothing doubles).
- **Incidents use server time.** `POST /incidents` refuses a start in the future, so a simulated clock cannot backdate
  them; the rehearsal opens each incident at server time. The numbers come from the CMMS, as the goal doc says.
- **Live run, case study:** with the plan clock starting at sign-off today, the case study shows "Faults solved 0".
