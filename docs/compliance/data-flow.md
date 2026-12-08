# Data flow

```
 Plant network                                              Racklore (cloud region, or the on-site server)
 ┌──────────────────────────┐   HTTPS (outbound only)       ┌──────────────────────────────────────────────┐
 │ PLC / HMI / OPC UA / MQTT │◀─read── Collector (Windows) ──▶│ API ── Postgres (RLS per company)            │
 │ exports: L5X, AML, GX CSV │         watches folders       │  │   ── object storage (uploaded files)      │
 └──────────────────────────┘                               │  └─ worker (jobs)                             │
 Engineers' browsers / phones ─────── HTTPS ───────────────▶│ web app                                       │
                                                            │  optional ──HTTPS──▶ AI provider (if enabled) │
                                                            └──────────────────────────────────────────────┘
```

| Data | Source | Stored | Leaves the plant? |
|---|---|---|---|
| Controller project exports (L5X, AML, GX Works CSV) | upload or collector | parsed devices in Postgres; file in object storage | Cloud: yes, to the region. On-site: no |
| Live machine state and tag samples | collector (read-only) | Postgres | Cloud: yes. On-site: no |
| Incidents, 8D reports, SOPs, LOTO records, audit trail | people in the app | Postgres | Cloud: yes. On-site: no |
| Photos, manuals | upload | object storage | Cloud: yes. On-site: no |
| Text sent to AI (fault text, manual excerpts) | AI features, only when enabled | not stored by us (usage counts only) | Only if AI is turned on |

Nothing flows back into the plant's control network. The collector opens no inbound port.
