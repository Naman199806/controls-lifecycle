# Test before you connect to a plant (plant in a box)

Before the collector reads a real line, play a bad day against a **simulated** one. `services/plantsim` runs a packaging line from
a seed, writes down exactly what it did (every stop, count and alarm, with true timestamps), and serves the same line over OPC UA,
MQTT Sparkplug B, a SQL stop table and a watched folder of CSV exports. The collector reads it read-only, the API stores what it
sends, and the rig compares what was **stored** with what **happened**.

> A pass is a simulated test. It is **not** validation on a real plant: it says nothing about your network, your PLC program or
> your tag names. For that, run the soak below on your own demo equipment, then a pilot.

## Run it

```
pip install -e packages/parser -e packages/rules ... -e services/collector[dev] -e services/plantsim   # see .github/workflows/plant-rig.yml
python -m plantsim list
python -m plantsim run --scenario network_drop            # one scenario (a comma list works too)
python -m plantsim run --scenario all --report out/       # all of them, plus the readiness report
```

A shift is time compressed: 8 simulated hours play in 10 to 35 seconds, because only the timestamps are simulated. CI
(`plant-rig.yml`) runs everything on pushes that touch `services/collector/**` or `services/plantsim/**`, and nightly. On a small
machine run one scenario at a time. The same scenarios run as `tests/e2e/test_plant_in_a_box.py`.

## What each scenario proves

| Scenario | What it proves |
|---|---|
| `normal_shift` | The baseline: every stop, count and alarm stored exactly once; the health page stays green. |
| `network_drop` | 5 minutes without the line. What happened inside the gap is **marked missing, never filled in**; stops that began inside it are stored starting when data returned; the page warns, then clears. |
| `flapping_link` | Six short drops in an hour: no duplicate stops, no stop lost that straddles a reconnect, the collector never gets stuck. |
| `plc_restart` | Tags go Bad quality, counters restart at 0. Bad readings are never stored; the reset is not counted as a jump; counts equal the truth less only the parts made while the PLC was unreadable. |
| `tag_renamed`, `tag_removed` | A tag changes under the signal map. The page shows the stale tag, nothing is invented for the missing counts, stops are unaffected. |
| `sparkplug_rebirth` | The edge node births again with new aliases; the collector learns them and loses nothing. |
| `alarm_flood` | 500 alarms in a minute. Stops and counts stay exact; MQTT stores every change, OPC UA samples the burst and ends on the true value. |
| `stuck_alarm` | An alarm that never clears stays active to the end of the shift and opens no phantom stop. |
| `out_of_order_duplicates` | Late and doubled messages: stops are rebuilt from source timestamps, a repeat is stored once. |
| `clock_off_3_min`, `collector_clock_off` | A PLC clock 3 minutes off shifts stored times by exactly that (fix the PLC clock). A collector host clock 3 minutes off is flagged on the connection page. |
| `dst_change` | A night shift across the 2 a.m. change. UTC sources are unaffected. A CSV in local wall-clock time with no zone is stored as written: a documented limitation, shown as such. |
| `bad_values` | NaN, negative and huge readings never crash the collector or reach the API as NaN; stops and counts stay exact. |
| `unit_change` | The new unit is stored as sent (never rescaled); nothing else moves. |
| `files_normal`, `sql_locked`, `csv_half_written`, `csv_dropped_twice` | The stop table and CSV folder: a locked table is retried, a half-written file is never uploaded, the same file dropped twice is uploaded once, and no stop is lost or doubled. |
| `api_down_2h` | The API unreachable for 2 hours: the collector buffers and replays with no stop lost or doubled; the page says "connection down" while it lasts. |
| `collector_restart` | The collector stopped for 4 minutes. OPC UA gives back the current value with its original timestamp, so stops are recovered. A Sparkplug subscriber cannot ask for a rebirth, so MQTT data returns at the edge node's next birth. |
| `outbox_nearly_full` | The disk holds 80 readings and the API is down for 2 hours: the oldest are dropped first, every drop is counted, the newest replay in order. |

## What is checked in every scenario

1. **No lost stops and no duplicate stops** against ground truth (start, end and reason within 5 seconds).
2. **Counts and availability within 1 point** of ground truth, or exactly the documented gap (for example, parts made while the
   PLC was restarting cannot be counted; the rig states how many it allows).
3. **The connection health page** shows the right warning and it clears when the fault ends.
4. **Zero write attempts**: the simulated OPC UA server records every write that reaches it, the MQTT spy flags any publish the edge
   node did not make, the SQL table and every dropped file are compared with what the plant left.
5. **The collector never crashes** and process memory stays flat.

## Read the report

`python -m plantsim run --scenario all --report out/` writes `plant-readiness-report.md` and `.json`. The first table has one
row per scenario: **Result**, how many **checks** passed, and the **documented gap**, the difference that is expected and
explained. A FAIL row has a section below with the check that failed and what differed. The last section lists findings the rig made
(open issues in other parts of the system, and bugs it found in the collector and what fixed them).

## Soak on your own demo equipment

There is no ground truth on real gear, so the soak checks what can be checked: it connects, browses, reads with good quality, samples
at a steady rate, reconnects when you pull the cable and put it back, and never writes. Works with a Siemens S7-1200 (OPC UA),
Ignition Maker Edition, Microsoft OPC PLC or a Kepware demo.

```
python -m plantsim soak --opcua opc.tcp://192.168.0.10:4840 --minutes 60 --report out/
python -m plantsim soak --mqtt broker.local:1883 --minutes 60
```

During the soak, **pull the network cable for a minute and plug it back in**; the check "reconnects after the cable is pulled" needs
that. Use a read-only OPC UA user (`docs/connect/opcua.md`). The report is labelled "soak on demo equipment".

## Limits you should know

* The simulated clock follows what the collector has delivered (the rig waits for each moment to reach the API before the next one), so a slow computer gives the same result as a fast one. Without that, the API would close open stops at a clock that is ahead of the data.
* The API in the rig is the real routes on the e2e suite's in-memory store stand-ins, not Postgres.
* The simulator publishes what a well-behaved PLC would. It cannot know your quirks: run the soak on your own equipment.
* Everything is read-only toward the simulated plant, as it must be toward a real one.

## Test on one machine

The first real PLC is tested with one person beside it. Open the connection (Settings › Integrations › Live connections)
and, once values have arrived, choose **Test on one machine**. Name the machine and the person; the run lasts two hours
unless you say otherwise (30 minutes at least). It is stored in Racklore, so it goes on after a closed laptop or a restart,
and it can be stopped. Racklore only reads: nothing is written to the PLC or the machine.

The person at the machine opens the same page on a phone and taps what they see: *it stopped now*, *it runs again*, the
machine's counter at the start and at the end. Once in the run, if the machine's owner agrees, they pull the network cable
for five minutes and put it back; skipped, it shows as *not tried*. Taps are kept apart from the measured data and never
change it.

### Limits, fixed when the run starts

| Question | Pass | Cannot say |
|---|---|---|
| Every stop they saw is there | each has a measured stop with start and end within 10 s, or the PLC's cycle if slower | no stop seen |
| No stop they did not see | none measured beyond those (stops no longer than the limit, or under way at either end, are not counted) | no stop seen or measured |
| Parts equal the counter's difference | equal, apart from the parts made in the 10 s before each reading | no readings, no counter mapped, no part made |
| Nothing lost over the cable pull | no unread stretch over it | out under 4 minutes, not marked back in, nothing since, or nothing changed that we can see |
| PLC clock | within 10 s (the quickest value to arrive against our clock) | under 5 values |
| How late values came | 19 of 20 within 60 s, the cable pull left out | under 5 values |
| Share of time read | 98% or more, the cable pull left out | the collector does not report it |

A run shorter than 30 minutes passes nothing. The overall result is **fail** if any line fails, else **cannot say** if any
line cannot say, else **pass**.

### Likely cause of a failure

Fixed rules (`packages/rules/src/rules/machine_test.py`), in this order: the clock (off by more than the limit, or every
missed stop is there moved by the same amount); values lost over an unread stretch; the run-state tag changed when the
machine did (**wrong state value**) or did not (**wrong machine** or tag); for parts, a counter that went down (**reset**),
lost values, or the **wrong counter**. No cause ever changes the data.

### Real machine or simulator

Read from the connection: a label that says simulated or sample, a sample line, or our simulator's own tag names mean
**simulator**. **Real machine** needs an OPC UA, MQTT or native PLC source whose collector listed its tags without those
names. Anything else reads *not confirmed as a real machine*. Another vendor's PLC emulator cannot be told apart from a PLC. That is why the page says *looks like a real machine: no sign of a simulator*, and no more.

An hour after the end the result is kept as it is (up to a day later if the plant PC still holds values). A clock correction, a changed
map or raw values cleaned up after that do not alter it.

Which cable matters: between the plant PC and the internet, the collector keeps the values and sends them later. Between the
plant PC and the PLC, a PLC that keeps no history loses them, and the line fails.
