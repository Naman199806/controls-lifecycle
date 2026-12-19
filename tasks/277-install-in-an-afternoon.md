# 277 Install in an afternoon

Why: a pilot should go from 'yes' to first live data in one afternoon, without us on site.

Own: `services/collector/**` packaging, `apps/web/features/pilot-ready/**`, `features/go-live/**`.

1. **Collector installer:** a Windows MSI built in CI that runs as a service under a least-privilege account, has an outbound-only config, auto-updates with rollback, and uninstalls cleanly. Code signing is left as a documented manual step; never commit certificates.
2. **Go-live checklist** that checks itself: plant created, lines imported, people invited, connection healthy, first stop seen, baseline window chosen. Each item turns green from real signals, not ticks.
3. **Import from what plants already have:** line and machine list from Excel, people from a CSV or Entra export, stop reasons from an existing list, all with the 254 mapping preview.
4. **Time it:** a scripted run of the whole install on CI hardware, recorded in `docs/pilot/install-timing.md`. Target under 3 hours of human time.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Synthetic data only: no customer files, no real company names or logos. Normal PR, report under 200 words.
