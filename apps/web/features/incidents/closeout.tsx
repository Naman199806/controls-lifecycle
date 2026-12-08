"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, Field, Input } from "@/components/ui/primitives";
import { setIncidentStatus } from "./api";
import { closeBlockers, nextStatuses, statusVerb } from "./logic";
import type { IncidentStatus, IncidentView } from "./types";

/** Status moves. Resolve asks "what fixed it"; close needs every containment item done or deferred with a reason.
 *  The API enforces both; this form only asks for what it needs. */
export function Closeout({ view, onChanged }: { view: IncidentView; onChanged: () => void }) {
  const [target, setTarget] = useState<IncidentStatus | null>(null);
  const [fix, setFix] = useState("");
  const [note, setNote] = useState("");
  const [defer, setDefer] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [info, setInfo] = useState<string | null>(null);
  const moves = nextStatuses(view.status);
  const blockers = closeBlockers(view.actions);

  if (!moves.length) {
    return <p className="text-sm text-ink-muted">Closed {view.closed_at ? new Date(view.closed_at).toLocaleString() : ""}. The record is read-only.</p>;
  }

  async function submit() {
    if (!target) return;
    setBusy(true); setError(null); setInfo(null);
    try {
      const r = await setIncidentStatus(view.id, target, {
        fixText: target === "resolved" ? fix.trim() : undefined, note: note.trim() || undefined,
        defer: target === "closed" ? blockers.filter((a) => defer[a.id]?.trim()).map((a) => ({ action_id: a.id, reason: defer[a.id].trim() })) : [],
      });
      if (target === "resolved") {
        setInfo(r.summary_status === "ok" ? "Resolved. The summary was regenerated from the full log."
          : "Resolved. It is now searchable under \"Seen before\".");
      }
      setTarget(null); setFix(""); setNote(""); setDefer({});
      onChanged();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const undeferred = blockers.filter((a) => !defer[a.id]?.trim());
  return (
    <Card className="px-4 py-3" aria-label="Status">
      <div className="flex flex-wrap items-center gap-2">
        {moves.map((m) => (
          <Button key={m} variant={m === "resolved" || m === "closed" ? "primary" : "secondary"} aria-pressed={target === m}
            onClick={() => { setTarget(target === m ? null : m); setError(null); }}>
            {statusVerb(m, view.status)}
          </Button>
        ))}
      </div>
      {info && <p className="mt-2 text-sm text-success" role="status">{info}</p>}
      {target && (
        <form className="mt-3 space-y-3" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
          {target === "resolved" && (
            <Field label="What fixed it (required)" hint="One line the next person will search for">
              <Input value={fix} onChange={(e) => setFix(e.target.value)} placeholder="Replaced the worn infeed cam" maxLength={2000} autoFocus />
            </Field>
          )}
          {target === "closed" && blockers.length > 0 && (
            <div className="space-y-2 rounded-md border border-line bg-surface-sunken px-3 py-2">
              <p className="text-sm text-ink">These containment items are still open. Mark them done, or defer each with a reason:</p>
              {blockers.map((a) => (
                <Field key={a.id} label={`Defer "${a.title}" because`}>
                  <Input value={defer[a.id] ?? ""} onChange={(e) => setDefer((d) => ({ ...d, [a.id]: e.target.value }))} placeholder="Spare on order, due in 3 weeks" maxLength={500} />
                </Field>
              ))}
            </div>
          )}
          {target !== "resolved" && (
            <Field label="Note (optional)"><Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={4000} /></Field>
          )}
          {error != null && <ErrorNotice error={error} />}
          <div className="flex gap-2">
            <Button type="submit" variant="primary"
              disabled={busy || (target === "resolved" && !fix.trim()) || (target === "closed" && undeferred.length > 0)}>
              {busy ? "Saving…" : statusVerb(target, view.status)}
            </Button>
            <Button onClick={() => setTarget(null)} disabled={busy}>Cancel</Button>
          </div>
        </form>
      )}
    </Card>
  );
}
