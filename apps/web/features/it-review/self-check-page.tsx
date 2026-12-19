"use client";
/** /it-review: live status for the plant's IT person (brief 276): TLS, row-level security, audit, backups, collector.
 *  Each line says what was measured and which file proves it; a check that cannot be measured says so. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { useState } from "react";
import { useLoad } from "@/features/plants/use-load";
import { getSelfCheck, SELF_CHECK_USES_API } from "./api";
import { overallLine, sortChecks, statusBadge } from "./logic";

export function SelfCheckPage() {
  const { data, error, reload } = useLoad(getSelfCheck, []);
  const [checked, setChecked] = useState(false);
  return (
    <div className="mx-auto w-full max-w-4xl space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-ink">IT review: live status</h1>
          <p className="mt-1 text-sm text-ink-muted">Measured when you opened this page. Nothing here changes anything.</p>
        </div>
        <span className="flex items-center gap-2">{checked && <span role="status" className="text-xs text-ink-muted">Checked just now</span>}<Button onClick={() => { setChecked(true); reload(); }}>Check again</Button></span>
      </header>
      {!SELF_CHECK_USES_API && <p role="note" className="rounded-md bg-info-soft px-3 py-2 text-sm text-info">Sample data: connect the API to see your own status.</p>}
      {error != null && <ErrorNotice error={error} />}
      {data == null && error == null && <div role="status" aria-label="Running the checks" className="h-40 rounded-lg bg-surface-sunken" />}
      {data && (
        <Card>
          <CardHeader title={overallLine(data)} subtitle={`Checked ${new Date(data.checked_at).toLocaleString()}`} />
          <ul className="divide-y divide-line">
            {sortChecks(data.checks).map((c) => {
              const b = statusBadge(c.status);
              return (
                <li key={c.key} className="flex flex-wrap items-start gap-3 px-4 py-3">
                  <div className="w-28 shrink-0"><Badge tone={b.tone}>{b.label}</Badge></div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-ink">{c.label}</p>
                    <p className="text-sm text-ink-muted">{c.detail}</p>
                    <p className="mt-1 break-all font-mono text-xs text-ink-faint">Proof: {c.proof}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        </Card>
      )}
      <p className="text-sm text-ink-muted">Sending this to your security team? The full pack and the questionnaire are on the <a className="text-accent-strong underline" href="/trust">trust page</a>.</p>
    </div>
  );
}
