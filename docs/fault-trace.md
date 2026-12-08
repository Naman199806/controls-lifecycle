# Fault-to-logic trace (brief 92)

When a fault code shows on the HMI, open **Machine → PLC logic** (`/machines/{id}/fault-trace?code=E-104`) to see
the PLC logic behind it. The page shows the rungs that turn the fault on, each condition resolved to its input,
card and catalog number, and live values when a collector is connected. It is read-only: it never connects to
a PLC for programming and never writes to one.

## How it works

| Step | Where | What decides |
|---|---|---|
| Rung trees, cross-reference, alias resolution | `parser.formats.logic_trace` (`build_logic_index`) | Text analysis of the L5X (defusedxml) |
| Fault code to tag | `rules.fault_trace.find_tags` / `choose` | Fixed ranking, every match labelled |
| Setter / reset / reader rungs, upstream timers and bits | `rules.fault_trace.build_fault_trace` | Instruction tables (Rockwell 1756-RM003) |
| Live evaluation (true / false / unknown) | `rules.fault_trace.evaluate_rung` | 1756-RM003 semantics; IEC 61131-3 for ST |
| Plain-language explanation | `ai.features.rung_explain` | AI rewords, fixed guardrails filter |
| HTTP | `services/api/.../routes/fault_trace.py` | |
| Screen | `apps/web/features/fault-trace/` (`RungView`, `FaultTraceView`) | |

### Fault code to tag (rank: best first)
1. **HMI alarm map** (brief 91 `store.alarm_maps`): `fault_code → tag[.bit]`.
2. **Tag description** or **rung / ST comment** that names the code (`E-104` also matches `E104`, `E_104`).
3. **Tag name** that contains the code (codes with letters and digits only).
4. **Fault meaning**: every significant word of the fault library meaning appears in a tag name or description.
5. **Alarm array index**: a numeric code `12` → `Alarm[12]` on an alarm-named BOOL array.

When more than one tag ties at the best rank the answer is `ambiguous`. All matches are listed and nothing is
picked. The user chooses with `?tag=`.

### Cross-reference
Writes: OTE, OTL (sets), OTU, CLR, RES (resets), MOV/COP/CPS/FLL/math destinations, TON/TOF/RTO/CTU/CTD
structures, and ST `:=` assignments. A reference matches the tag directly, as a member (`Jam_Tmr.DN`), as the
whole containing tag (`MOV(x, Alarm)`), or through an alias / module address. Conditions are the XIC/XIO,
compares (EQU..GEQ, LIM, MEQ), one-shots and timer bits on the paths that feed the output. Internal bits and
timer DN/TT/EN are followed **upstream** up to two levels (max 8 rungs), so a jam fault leads to the timer and
then to the photo-eye input.

### Live values
`POST /machines/{id}/fault-trace/watch` adds the trace's condition tags to the collector watch list
(`store.live_watch.add(..., reason="fault_trace", ttl_minutes=60)`). The collector reads them read-only and
posts them through `POST /collector/samples`. The trace reads the latest values from `store.process_params`.

- **Connected**: a live source for the machine seen in the last 5 minutes.
- **Stale**: a value older than **30 s**. It is shown as stale and is never used as current. The condition is
  then "unknown/stale", never true or false.
- **Evaluation**: three-valued. Series = AND, branch = OR, unknown propagates. One-shots pass power and are
  labelled (a snapshot cannot see the one scan they are true). ST lines inside IF/CASE blocks are not evaluated.

### Explanation (AI, labelled)
`POST /machines/{id}/fault-trace/explain` needs `ai:use` and `plant:read`. The fixed rules:
- citations must name a rung in the trace, or the answer falls back to the rule summary;
- sentences that suggest forcing, bypassing, jumpering, toggling or setting bits, online edits or preset/logic
  changes are removed and counted;
- "right now" is only stated from current values;
- every answer carries the lockout/tagout reminder (OSHA 29 CFR 1910.147) and the read-only rule.

Without a provider, the explanation is generated from the trace and labelled "Generated from the logic, no AI".

## Scope by vendor
| Export | Logic? | Trace |
|---|---|---|
| Rockwell L5X (whole controller, with routines) | Yes | Full |
| Siemens AML (TIA Portal) | No, hardware only | "Logic not imported": a TIA Openness logic export (SimaticML) is needed, not read yet |
| Mitsubishi GX Works CSV | No, devices only | "Logic not imported" |

## API
```
GET  /machines/{id}/fault-trace?code=E-104[&tag=Flt_Guard]   plant:read
POST /machines/{id}/fault-trace/watch    {code, tag?}          plant:read
POST /machines/{id}/fault-trace/explain  {code, tag?}          ai:use + plant:read
```
`status`: `ok | ambiguous | no_match | logic_not_imported`. The response carries `snapshot`, a compact JSON
copy to attach to an incident timeline event (brief 88).

## Troubleshooting
| Symptom | Look here |
|---|---|
| Wrong tag for a code | `matches[].method/evidence`; import the HMI alarm map (brief 91) |
| "Logic not imported" with an L5X | The export has no routines: export the whole controller with logic |
| Values never current | Collector connected? Tags on the watch list? Sample timestamps within 30 s? |
| A rung shows "Rung text not read" | `LogicIndex.warnings`: unbalanced branch/instruction in the export |
