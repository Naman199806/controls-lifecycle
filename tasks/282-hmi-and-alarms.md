# 282 HMI alarms and operator events, live

Why: the HMI already knows why a machine stopped: its alarm text, when it was acknowledged and cleared. Reading it gives accurate stop reasons without asking operators.

Own: new collector sources `sources/alarms/**`, store alarm tables, and `features/live` alarm views.

1. **Read alarm history, read-only:**
   - OPC UA Alarms & Conditions subscriptions;
   - the Ignition alarm journal (SQL view);
   - the FactoryTalk Alarms and Events database (SQL, read-only login);
   - WinCC / TIA alarm logging (SQL or CSV archive);
   - a generic CSV alarm export as fallback.
2. **Join alarms to stops:** the first-out alarm at the stop's start becomes the suggested reason, with the alarm text shown. People confirm or change it, and confirmed pairs train the mapping by fixed rules.
3. **Alarm KPIs** per ISA-18.2 (alarm rate per hour, standing and chattering alarms, flood periods), shown to controls.
4. **Tests** with synthetic alarm journals for each source.

Hard rule from CLAUDE.md: read-only toward plant systems, always. No code path may write a tag, download a program, change a mode or acknowledge an alarm; a test proves each driver has no write call. Synthetic data and simulators only. Done means: your own unit tests, tsc and lint where web is touched, and simulator tests in CI. Normal PR, report under 200 words.
