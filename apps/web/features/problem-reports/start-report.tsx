"use client";
import { useState } from "react";
import { Button, Card, CardHeader } from "@/components/ui/primitives";
import { createReport } from "./api";
import type { ProblemReport, ReportKind } from "./types";

const KINDS: { kind: ReportKind; title: string; body: string }[] = [
  { kind: "3d", title: "3D · quick report", body: "Problem, containment, root cause and corrective action. For a one-off breakdown." },
  { kind: "8d", title: "8D · full problem solving", body: "Team, is / is-not, occurrence and escape root causes, permanent fix, validation and prevention. For customer or recurring issues." },
];

/** Start a 3D or 8D for an incident. The AI drafts from the incident log (every line cited, nothing invented). */
export function StartReport({ incidentId, existing, onCreated }: {
  incidentId: string; existing: ReportKind[]; onCreated: (r: ProblemReport) => void;
}) {
  const [draft, setDraft] = useState(true);
  const [busy, setBusy] = useState<ReportKind | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function start(kind: ReportKind) {
    setBusy(kind); setError(null);
    try { onCreated(await createReport(incidentId, kind, draft)); }
    catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  }

  return (
    <Card>
      <CardHeader title="Start a problem-solving report"
        subtitle="Drafted from the incident timeline. You edit everything; fixed rules check it before review." />
      <div className="grid gap-3 px-4 py-3 md:grid-cols-2">
        {KINDS.map((k) => (
          <div key={k.kind} className="flex flex-col justify-between gap-3 rounded-lg border border-line p-3">
            <div>
              <h3 className="text-sm font-semibold text-ink">{k.title}</h3>
              <p className="mt-1 text-sm text-ink-muted">{k.body}</p>
            </div>
            <Button variant={k.kind === "3d" ? "primary" : "secondary"} disabled={busy !== null || existing.includes(k.kind)}
              onClick={() => start(k.kind)}>
              {existing.includes(k.kind) ? `This incident has a ${k.kind.toUpperCase()}` : busy === k.kind ? "Drafting…" : `Start a ${k.kind.toUpperCase()}`}
            </Button>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-3">
        <label className="flex items-center gap-2 text-sm text-ink">
          <input type="checkbox" className="size-4 accent-accent" checked={draft} onChange={(e) => setDraft(e.target.checked)} />
          Let the AI draft it from the log (AI suggestion · cited · needs review)
        </label>
        {error && <p className="text-sm text-danger" role="alert">{error}</p>}
      </div>
    </Card>
  );
}
