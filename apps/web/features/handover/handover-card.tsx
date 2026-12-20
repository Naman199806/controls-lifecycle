"use client";
/** One handover, phone first (brief 289): the summary, then what matters in reading order, each line linked to its
 *  source. The outgoing lead adds a note (typed or spoken), signs; the incoming lead acknowledges. Fixed rules picked
 *  the lines; no AI wrote any of this. */
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { canRecognize, listen, type Listening } from "@/features/voice/speech";
import { acknowledgeHandover, getHandoverText, saveNotes, signHandover } from "./api";
import { canAcknowledge, canSign, groupItems, statusText, windowText } from "./logic";
import type { Handover } from "./types";

export function HandoverCard({ h, onChange }: { h: Handover; onChange: (h: Handover) => void }) {
  const [note, setNote] = useState(h.lead_note ?? "");
  const [voice, setVoice] = useState(h.voice_note ?? "");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);
  const [heard, setHeard] = useState<string | null>(null);
  const rec = useRef<Listening | null>(null);
  useEffect(() => () => rec.current?.abort(), []);

  async function run(f: () => Promise<Handover>) {
    setBusy(true);
    setError(null);
    try { onChange(await f()); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  const speak = () => {
    if (heard !== null) { rec.current?.stop(); return; }
    setHeard("");
    rec.current = listen("en-US", {
      onPartial: setHeard,
      onFinal: (t) => { setHeard(null); if (t) setVoice((v) => (v ? `${v} ${t}` : t)); },
      onError: () => setHeard(null),
    });
    if (!rec.current) setHeard(null);
  };
  async function copyText() {
    setError(null);
    try { await navigator.clipboard.writeText(await getHandoverText(h.id)); setCopied(true); } catch (e) { setError(e); }
  }
  const groups = groupItems(h.items);

  return (
    <article aria-label={`Handover, shift ${h.shift_name}`} className="space-y-4">
      <Card>
        <CardHeader title={`Shift ${h.shift_name}`} subtitle={windowText(h)} actions={<Badge tone={h.status === "acknowledged" ? "success" : h.status === "signed" ? "accent" : "neutral"}>{statusText(h.status)}</Badge>} />
        <p className="px-4 py-3 text-base text-ink">{h.summary}</p>
      </Card>

      {groups.length === 0 && <p className="rounded-md border border-line bg-surface px-4 py-3 text-sm text-ink-muted">Nothing to report from this shift&rsquo;s records.</p>}
      {groups.map((g) => (
        <Card key={g.kind} aria-label={g.title}>
          <CardHeader title={g.title} />
          <ul className="divide-y divide-line">
            {g.items.map((i) => (
              <li key={`${i.source_kind}-${i.source_id}`}>
                <Link href={i.href} className="flex min-h-11 items-center justify-between gap-3 px-4 py-2 text-sm text-ink hover:bg-surface-sunken">
                  <span className="min-w-0 break-words">{i.text}</span>
                  {i.safety && <Badge tone="danger">Safety</Badge>}
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      ))}
      <p className="px-1 text-xs text-ink-muted">{h.rule}</p>
      <Button className="min-h-11 w-full sm:w-auto" onClick={copyText}>{copied ? "Copied" : "Copy as text"}</Button>

      <Card>
        <CardHeader title="Outgoing lead&rsquo;s note" />
        <div className="space-y-3 px-4 py-3">
          {h.can_edit ? (
            <>
              <Field label="Note for the next shift">
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={4000}
                  className="w-full rounded-md border border-line bg-surface px-3 py-2 text-base text-ink" />
              </Field>
              <Field label="Spoken note (transcript)" hint={canRecognize() ? "Tap Record, talk, tap Stop. Check the words before saving." : "Voice is not available in this browser: type the note instead."}>
                <textarea value={heard ?? voice} onChange={(e) => setVoice(e.target.value)} rows={2} maxLength={4000} readOnly={heard !== null}
                  className="w-full rounded-md border border-line bg-surface px-3 py-2 text-base text-ink" />
              </Field>
              <div className="flex flex-wrap gap-2">
                {canRecognize() && <Button className="min-h-11" onClick={speak} aria-pressed={heard !== null}>{heard !== null ? "Stop recording" : "Record a voice note"}</Button>}
                <Button className="min-h-11" disabled={busy} onClick={() => run(() => saveNotes(h.id, { lead_note: note, voice_note: voice }))}>Save notes</Button>
              </div>
            </>
          ) : (
            <>
              <p className="text-sm text-ink">{h.lead_note ?? "No written note."}</p>
              {h.voice_note && <p className="text-sm text-ink-muted">Spoken: {h.voice_note}</p>}
            </>
          )}
        </div>
      </Card>

      {(h.can_sign || h.can_acknowledge) && (
        <Card>
          <CardHeader title={h.can_sign ? "Sign this handover" : "Take over the line"} subtitle={h.can_sign ? "Signing freezes it. The incoming lead acknowledges." : `Signed by ${h.signed_name ?? "the outgoing lead"}.`} />
          <div className="space-y-3 px-4 py-3">
            <Field label="Your name"><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoComplete="name" className="h-11" /></Field>
            {h.can_sign
              ? <Button variant="primary" className="min-h-11 w-full" disabled={busy || !canSign(h, name)} onClick={() => run(() => signHandover(h.id, name.trim()))}>Sign handover</Button>
              : <Button variant="primary" className="min-h-11 w-full" disabled={busy || !canAcknowledge(h, name)} onClick={() => run(() => acknowledgeHandover(h.id, name.trim()))}>Acknowledge handover</Button>}
          </div>
        </Card>
      )}
      {h.status !== "draft" && (
        <p role="status" className="px-1 text-sm text-ink-muted">
          Signed by {h.signed_name}{h.acknowledged_name ? `; acknowledged by ${h.acknowledged_name}` : "; not acknowledged yet"}.
        </p>
      )}
      {error != null && <ErrorNotice error={error} />}
    </article>
  );
}
