"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { addAction, editSummary, generateSummary } from "./api";
import type { SuggestedAction, SummaryVersion } from "./types";

const KIND_LABEL = { containment: "Containment", corrective: "Corrective", preventive: "Preventive" } as const;

function Cites({ ids, labels }: { ids: string[]; labels: Map<string, string> }) {
  return (
    <span className="ml-1 inline-flex flex-wrap gap-1 align-middle">
      {ids.map((id) => (
        <a key={id} href={`#event-${id}`} className="rounded bg-surface-sunken px-1 font-mono text-[11px] text-ink-muted hover:text-ink"
          title="Jump to the cited event">{labels.get(id) ?? "event"}</a>
      ))}
    </span>
  );
}

/** "What happened / tried / current state / next step", every line citing events. AI is labelled; a person can
 *  edit (every version is kept); suggested items are created only when a person confirms each. */
export function SummaryPanel({ incidentId, summary, labels, readOnly, onChanged }: {
  incidentId: string;
  summary: SummaryVersion | null;
  labels: Map<string, string>;
  readOnly: boolean;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState<Set<string>>(new Set());

  async function regenerate() {
    setBusy(true); setError(null); setMessage(null);
    try {
      const r = await generateSummary(incidentId);
      if (r.ai_status !== "ok") setMessage(r.message ?? "No summary this time.");
      onChanged();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  async function save() {
    if (editing == null) return;
    setBusy(true); setError(null);
    try { await editSummary(incidentId, editing); setEditing(null); onChanged(); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }

  async function confirm(a: SuggestedAction) {
    setError(null);
    try {
      await addAction(incidentId, { kind: a.kind, title: a.title, source_event_id: a.cites[0] ?? null });
      setConfirmed((s) => new Set(s).add(a.title));
      onChanged();
    } catch (e) { setError(e); }
  }

  const sections = summary?.body.sections ?? [];
  const suggested = (summary?.body.suggested_actions ?? []).filter((a) => !confirmed.has(a.title));
  return (
    <Card aria-label="Summary">
      <CardHeader title="Summary"
        subtitle={summary ? <span className={summary.origin === "ai" ? "text-info" : "text-ink-muted"}>{summary.label}</span> : "Readable in 30 seconds"}
        actions={!readOnly && (
          <div className="flex gap-2">
            {summary && editing == null && <Button size="sm" onClick={() => setEditing(summary.text)}>Edit</Button>}
            <Button size="sm" variant={summary ? "secondary" : "primary"} onClick={regenerate} disabled={busy}>
              {busy ? "Working…" : summary ? "Regenerate" : "Summarise"}
            </Button>
          </div>
        )} />
      <div className="space-y-3 px-4 py-3">
        {error != null && <ErrorNotice error={error} />}
        {message && <p className="text-sm text-ink-muted">{message}</p>}
        {editing != null ? (
          <div className="space-y-2">
            <label htmlFor="summary-edit" className="text-xs font-medium text-ink">Your version (the AI version is kept)</label>
            <textarea id="summary-edit" rows={10} value={editing} onChange={(e) => setEditing(e.target.value)} maxLength={8000}
              className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-accent" />
            <div className="flex gap-2">
              <Button variant="primary" size="sm" onClick={save} disabled={busy || !editing.trim()}>Save edit</Button>
              <Button size="sm" onClick={() => setEditing(null)}>Cancel</Button>
            </div>
          </div>
        ) : !summary ? (
          <p className="text-sm text-ink-muted">No summary yet. Summarise to get what happened, what was tried, where it stands and the next step, each line pointing at the timeline.</p>
        ) : sections.length ? (
          sections.map((s) => (
            <section key={s.key}>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{s.title}</h3>
              {s.lines.length ? (
                <ul className="mt-1 space-y-1 text-sm text-ink">
                  {s.lines.map((l, i) => <li key={i}>{l.text}<Cites ids={l.cites} labels={labels} /></li>)}
                </ul>
              ) : <p className="mt-1 text-sm text-ink-faint">Nothing in the log yet.</p>}
            </section>
          ))
        ) : (
          <p className="whitespace-pre-line text-sm text-ink">{summary.text}</p>
        )}
        {!readOnly && editing == null && suggested.length > 0 && (
          <div className="rounded-md border border-line bg-surface-sunken px-3 py-2">
            <p className="text-xs font-semibold text-ink">Suggested action items · AI suggestion · confirm each</p>
            <ul className="mt-2 space-y-2">
              {suggested.map((a) => (
                <li key={a.title} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <span><Badge tone="neutral">{KIND_LABEL[a.kind]}</Badge> <span className="text-ink">{a.title}</span><Cites ids={a.cites} labels={labels} /></span>
                  <Button size="sm" onClick={() => confirm(a)}>Add item</Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Card>
  );
}
