"use client";
/** Sign-offs on the approved version: a person was trained and observed doing it, optionally by a trainer. They are
 *  evidence for the skills matrix (a proposal for the supervisor, never an automatic level). */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, EmptyState, Field, Input, Select, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getMatrix, listSignoffs, signOff } from "./api";
import { formatUtc, skillsHref } from "./logic";
import type { Sop } from "./types";

export function Signoffs({ sop }: { sop: Sop }) {
  const list = useLoad(() => listSignoffs(sop.id), [sop.id]);
  const crew = useLoad(() => getMatrix(sop.line_id).then((m) => m.people), [sop.line_id]);
  const [person, setPerson] = useState("");
  const [trainer, setTrainer] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const approved = sop.status === "approved";

  async function submit() {
    setBusy(true); setError(null);
    try { await signOff(sop.id, person, trainer || null, note); setPerson(""); setTrainer(""); setNote(""); list.reload(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
      <Card>
        <CardHeader title="Signed off" subtitle={`On version ${sop.version} and earlier versions`} />
        {list.error != null ? <div className="px-4 py-3"><ErrorNotice error={list.error} /></div>
          : !list.data ? <div className="space-y-2 px-4 py-3"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-5 w-1/2" /></div>
          : list.data.length === 0 ? <div className="px-4 py-3"><EmptyState title="Nobody has signed off yet" body="When someone has been trained and observed doing it, sign them off here. It counts as evidence in the skills matrix." /></div>
          : (
            <ul className="divide-y divide-line">
              {list.data.map((o) => (
                <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
                  <span><span className="font-medium">{o.person_name}</span>{o.trainer_name && <span className="text-ink-muted"> · trained by {o.trainer_name}</span>}
                    {o.note && <span className="text-ink-muted"> · “{o.note}”</span>}</span>
                  <span className="text-xs tabular-nums text-ink-muted">v{o.sop_version} · {formatUtc(o.signed_at)}</span>
                </li>
              ))}
            </ul>
          )}
        <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">Sign-offs propose skill levels in the <Link className="text-accent-strong hover:underline" href={skillsHref(sop.line_id)}>skills matrix</Link>; a supervisor confirms them.</p>
      </Card>
      <Card>
        <CardHeader title="Sign someone off" />
        <div className="space-y-3 px-4 py-3">
          {!approved ? <p className="text-sm text-ink-muted">Only an approved version can be signed off.</p> : (
            <>
              <Field label="Person">
                <Select value={person} onChange={(e) => setPerson(e.target.value)}>
                  <option value="">Choose…</option>
                  {(crew.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}{p.shift ? ` (${p.shift})` : ""}</option>)}
                </Select>
              </Field>
              <Field label="Trainer (optional)">
                <Select value={trainer} onChange={(e) => setTrainer(e.target.value)}>
                  <option value="">None</option>
                  {(crew.data ?? []).filter((p) => p.id !== person).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </Select>
              </Field>
              <Field label="Note"><Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What you observed" /></Field>
              {error && <p role="alert" className="text-sm text-danger">{error}</p>}
              <Button variant="primary" disabled={!person || busy} onClick={submit}>Sign off</Button>
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
