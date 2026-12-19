# 275 Real-plant connection kit

Why: live data has only run on public replays and our simulator. The first pilot fails if the first connection to a real OPC UA server or MQTT broker takes days.

Own: `packages/integrations/**` connectors, `apps/web/features/connections/**`, new `docs/connect/field-guide.md`.

1. **Test against real servers in CI** (containers, read-only): open62541 or Eclipse Milo OPC UA with security modes None, Sign and SignAndEncrypt plus username and certificate auth; Mosquitto and EMQX for MQTT and Sparkplug B. Cover reconnect, server restart, cert rotation and clock skew.
2. **Tag mapping wizard:** browse the address space, pick tags for running, count and fault code per machine, preview 5 minutes of values, then save. Bulk-map by name pattern.
3. **Connection health:** each tag's last value and age, the reason in plain words when it's stale, and a one-click diagnostic bundle (no secrets) the plant can send us.
4. **Field guide:** a step-by-step for plant IT with firewall ports, an outbound-only option, a read-only account checklist and a rollback. Every claim tested.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Synthetic data only: no customer files, no real company names or logos. Normal PR, report under 200 words.
