# 378 Know before you go

The first real machine will be in someone's shop. We get one visit. Today `collector doctor` checks our side (folders, API, key) and the wizard checks the connection once everything is installed. Nothing answers, days before: can we read this machine at all, and what must be ready?

1. A page "Before the visit", opened from the connect page and by a guest link that needs no account: at most eight questions the shop can answer without a programmer (maker and model as printed on the PLC, photo allowed; a free network port; who may say yes; a Windows PC beside it; does it have a parts counter on its screen).
2. The answer comes from fixed, cited rules in one file: which way we would read it (existing drivers and `docs/connect` only), what must be switched on in the PLC and by whom, what we cannot read. Three results: "we can read this", "we can, if ...", "we cannot today". An unknown model is "ask us", never a yes. No AI decides.
3. A check that runs on the laptop, without installing a service: `collector reach <address>`. It says in plain words whether the device answers, on which port, whether the security setting fits and which tags look like state and counter. Only reads; one connection at a time; it stops after a minute; no scan of the network, only the address given.
4. It works without internet and writes one small file the person can send. No secrets, no values beyond the few it shows.
5. A one-page visit list to print: what to bring, the order of the two hours (374), what the owner is told: read only, what is stored, how it is removed afterwards.
6. Tests against the simulated servers (OPC UA, MQTT, direct PLC): reachable, wrong port, refused certificate, a login needed, an answer that never comes.

Owns: the page and its rules, `collector reach`, `docs/connect/field-guide.md`. Migration number 0378 only if the answers are stored.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
