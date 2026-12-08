# Lockout/tagout (LOTO) records

`/lines/{id}/loto` in the app. A digital LOTO log per machine. **It records what people did. It never
controls, isolates or energises equipment** and has no connection to any machine.

## Flow
1. **Template** (once per machine): the energy sources, each with kind (electrical, pneumatic, hydraulic,
   mechanical, gravity, thermal, chemical, stored electrical, radiation, other), label, isolation point and
   method ("Open Q1, lock, try start").
2. **Lock**: reason, the padlocks applied (person + lock number), optional incident. Energy sources are
   copied from the template (or listed for this job) and frozen on the record.
3. **Verify**: what was done to prove zero energy (try-start, gauge at 0 bar, test for absence of voltage).
4. **Release**: locks removed. Releasing an unverified record (job cancelled) needs a note.

A released record cannot change; lock details cannot change after locking; members cannot delete records.
Every step is in the audit trail (`loto_record.created/verified/released`). Records print from the record
page (print layout).

## Incidents prompt a record
When an incident's timeline has hands-on steps ("replaced", "cleared the jam", "opened the guard",
"adjusted", a part used...) and no LOTO record yet, the incident shows "Hands-on work: record a lockout".
Rule `loto.hands_on.v1` (keyword list in `services/api/src/api/routes/loto.py`), source OSHA 29 CFR
1910.147. The rule prompts a person; it never blocks or approves work.

This log supports, and does not replace, the site's energy-control program, written machine-specific
procedures and periodic inspections.
