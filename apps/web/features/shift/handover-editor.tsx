"use client";
/** The handover editor (brief 259): the draft the fixed rules built from the shift's own data. The engineer unticks or
 *  strikes lines, adds a note by voice or text, pins "watch this", then sends. Sending saves the result as the report's
 *  notes and signs it; the incoming lead acknowledges with the existing one-tap flow. Nothing here decides anything
 *  about the plant: every line is a fact with a link to where it came from. */
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Input } from "@/components/ui/primitives";
import { canRecognize, listen, type Listening } from "@/features/voice/speech";
import { FloorWork } from "@/features/write-access/needs";
import { ApiError } from "@/lib/api";
import { useOnline } from "../offline";
import { makeItem, queueOffline, useOfflineHandler, WaitingPanel } from "../offline/device";
import { editShiftReport, getShiftReport, signShiftReport } from "./api";
import { ComposedHandover } from "./handover-composed";
import {
  addNote, buildDraft, compose, composedText, editsKey, fitsLeadNotes, KIND_ORDER, KIND_TITLE, MAX_LEAD_NOTES, NO_EDITS, NO_SOURCES,
  parseEdits, pruneEdits, removeNote, togglePin, toggleStrike, type DraftLine, type Edits, type ShiftSources,
} from "./handover-draft";
import { loadShiftSources } from "./handover-sources";
import type { ShiftReport } from "./types";

function useEdits(reportId: string): [Edits, (e: Edits) => void] {
  const [edits, setEdits] = useState<Edits>(NO_EDITS);
  useEffect(() => {
    // Saved edits are only known after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    try { setEdits(parseEdits(window.localStorage.getItem(editsKey(reportId)))); } catch { setEdits(NO_EDITS); }
  }, [reportId]);
  const set = (e: Edits) => { setEdits(e); try { window.localStorage.setItem(editsKey(reportId), JSON.stringify(e)); } catch { /* kept in memory only */ } };
  return [edits, set];
}

function NoteBox({ onAdd }: { onAdd: (text: string) => void }) {
  const [text, setText] = useState("");
  const [heard, setHeard] = useState<string | null>(null);
  const ear = useRef<Listening | null>(null);
  const [voice, setVoice] = useState(false);
  // Whether the browser can listen is only known after mount.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { setVoice(canRecognize()); return () => ear.current?.abort(); }, []);
  function speak() {
    if (heard !== null) { ear.current?.stop(); return; }
    setHeard("");
    ear.current = listen(navigator.language || "en-US", {
      onPartial: (t) => setHeard(t),
      onFinal: (t) => { setHeard(null); if (t) setText((old) => `${old} ${t}`.trim()); },
      onError: () => setHeard(null),
    });
    if (!ear.current) setHeard(null);
  }
  function add() { onAdd(text); setText(""); }
  return (
    <div className="flex flex-wrap items-end gap-2 px-4 py-3 print:hidden">
      <label className="min-w-64 flex-1 text-sm text-ink">Add a note
        <Input className="mt-1" value={text} maxLength={400} placeholder="e.g. Cam is worn, replace it first" onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && text.trim()) add(); }} />
      </label>
      {voice && <Button aria-pressed={heard !== null} onClick={speak}>{heard !== null ? "Stop listening" : "Speak a note"}</Button>}
      <Button disabled={!text.trim()} onClick={add}>Add note</Button>
      {heard && <p role="status" className="basis-full text-xs text-ink-muted">Hearing: {heard}</p>}
    </div>
  );
}

function LineRow({ l, struck, pinned, onStrike, onPin }: { l: DraftLine; struck: boolean; pinned: boolean; onStrike: () => void; onPin: () => void }) {
  return (
    <li className="flex items-start gap-3 px-4 py-2 text-sm">
      <input type="checkbox" checked={!struck} onChange={onStrike} aria-label={`Keep: ${l.text}`} className="mt-1 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1">
        <span className={struck ? "text-ink-muted line-through" : "text-ink"}>
          {l.href ? <Link href={l.href} className="hover:underline" title={l.source}>{l.text}</Link> : <span title={l.source}>{l.text}</span>}
        </span>
        <span className="block text-xs text-ink-muted">{l.source}</span>
      </div>
      <Button size="sm" aria-pressed={pinned} aria-label={`Watch this: ${l.text}`} onClick={onPin} variant={pinned ? "primary" : "secondary"}>
        {pinned ? "★ Watch this" : "☆ Watch this"}
      </Button>
    </li>
  );
}

export function HandoverEditor({ report, onChange, head, extra }: { report: ShiftReport; onChange: (r: ShiftReport) => void; head: string; extra: DraftLine[] }) {
  const [sources, setSources] = useState<ShiftSources | null>(null);
  const [edits, setEdits] = useEdits(report.id);
  const [name, setName] = useState("");
  const [safety, setSafety] = useState(report.safety.events == null ? "" : String(report.safety.events));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let live = true;
    loadShiftSources(report).then((s) => { if (live) setSources(s); }, () => { if (live) setSources({ ...NO_SOURCES, failed: ["other sources"] }); });
    return () => { live = false; };
    // The draft is rebuilt when a different report opens, not on every edit of the same one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [report.id]);

  const lines = useMemo(() => [...buildDraft(report, sources ?? NO_SOURCES), ...extra], [report, sources, extra]);
  const live = useMemo(() => pruneEdits(edits, lines), [edits, lines]);
  const sections = useMemo(() => compose(lines, live), [lines, live]);
  const text = composedText(sections);
  const noteId = () => `note-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const safetyN = safety.trim() === "" ? null : Number(safety);
  const safetyOk = safetyN != null && Number.isInteger(safetyN) && safetyN >= 0;
  const can = !!name.trim() && safetyOk && fitsLeadNotes(text) && !busy;

  const online = useOnline();
  // Brief 294: sending the handover with no signal waits on the phone (notes and signature together, in one item).
  useOfflineHandler("handover_signature", async (item) => {
    const p = item.payload as { op: string; reportId: string; name: string; notes: string | null; safety: number };
    if (p.op !== "sign" || p.reportId !== report.id) return "skip";
    try {
      await editShiftReport(p.reportId, { lead_notes: p.notes, safety_events: p.safety, by_name: p.name });
      onChange(await signShiftReport(p.reportId, p.name));
    } catch (e) {
      if (e instanceof ApiError && (e.status === 409 || e.status === 412)) {
        const now = await getShiftReport(p.reportId).catch(() => null);
        if (now?.signed_name === p.name) { onChange(now); return; }   // it did get through before the signal dropped
      }
      throw e;
    }
  });
  async function send() {
    if (!can || safetyN == null) return;
    if (!online) {
      try {
        await queueOffline(makeItem({ kind: "handover_signature", target: `handover:${report.id}`, label: `Send handover for shift ${report.shift_name} (${name.trim()})`,
          payload: { op: "sign", reportId: report.id, name: name.trim(), notes: text || null, safety: safetyN } }));
      } catch (e) { setError(e); }
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await editShiftReport(report.id, { lead_notes: text || null, safety_events: safetyN, by_name: name.trim() });
      onChange(await signShiftReport(report.id, name.trim()));
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title="Draft from this shift's data" subtitle={<>{head}. Untick a line to leave it out, pin what the next shift must watch.</>}
          actions={<Badge tone="info">Fixed rules, every line links to its source</Badge>} />
        {sources?.failed.length ? <p role="status" className="px-4 pt-3 text-sm text-danger">Could not load: {sources.failed.join(", ")}. The draft is missing those lines.</p> : null}
        {!sources && <p className="px-4 pt-3 text-xs text-ink-muted" role="status">Adding work orders, PMs, rounds, changeovers and alerts…</p>}
        {KIND_ORDER.map((kind) => {
          const group = lines.filter((l) => l.kind === kind);
          return group.length ? (
            <section key={kind} aria-label={KIND_TITLE[kind]} className="border-b border-line last:border-0">
              <h3 className="px-4 pt-3 text-xs font-semibold text-ink-muted">{KIND_TITLE[kind]}</h3>
              <ul className="divide-y divide-line">
                {group.map((l) => <LineRow key={l.id} l={l} struck={live.struck.includes(l.id)} pinned={live.pinned.includes(l.id)}
                  onStrike={() => setEdits(toggleStrike(live, l.id))} onPin={() => setEdits(togglePin(live, l.id))} />)}
              </ul>
            </section>
          ) : null;
        })}
        {lines.length === 0 && <p className="px-4 py-3 text-sm text-ink-muted">The shift&apos;s data gave no lines. Add a note below.</p>}
        <section aria-label="Your notes" className="border-t border-line">
          {live.notes.length > 0 && (
            <ul className="divide-y divide-line">
              {live.notes.map((n) => (
                <li key={n.id} className="flex items-start gap-3 px-4 py-2 text-sm">
                  <span className="min-w-0 flex-1 text-ink">{n.text}</span>
                  <Button size="sm" aria-pressed={live.pinned.includes(n.id)} aria-label={`Watch this: ${n.text}`} variant={live.pinned.includes(n.id) ? "primary" : "secondary"}
                    onClick={() => setEdits(togglePin(live, n.id))}>{live.pinned.includes(n.id) ? "★ Watch this" : "☆ Watch this"}</Button>
                  <Button size="sm" aria-label={`Remove note: ${n.text}`} onClick={() => setEdits(removeNote(live, n.id))}>Remove</Button>
                </li>
              ))}
            </ul>
          )}
          <NoteBox onAdd={(t) => setEdits(addNote(live, t, noteId()))} />
        </section>
      </Card>

      <Card aria-label="What the next shift will read">
        <CardHeader title="What the next shift will read" subtitle={`${text.length} of ${MAX_LEAD_NOTES} characters`} />
        <div className="px-4 py-3"><ComposedHandover sections={sections} /></div>
      </Card>

      <WaitingPanel kinds={["handover_signature"]} />
      <FloorWork><Card className="print:hidden">
        <CardHeader title="Send to the next shift" subtitle="Saves this as the handover notes and signs it. The incoming lead acknowledges with one tap." />
        <div className="flex flex-wrap items-end gap-3 px-4 py-3">
          <label className="text-sm text-ink">Your name
            <Input className="mt-1" aria-label="Your name (outgoing)" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="e.g. Ana" />
          </label>
          <label className="text-sm text-ink">Safety events this shift
            <Input className="mt-1 w-24" aria-label="Safety events (outgoing)" inputMode="numeric" value={safety} onChange={(e) => setSafety(e.target.value.replace(/\D/g, ""))} />
          </label>
          <Button variant="primary" disabled={!can} onClick={send}>{busy ? "Sending…" : "Send handover"}</Button>
        </div>
        {!fitsLeadNotes(text) && <p role="alert" className="px-4 pb-3 text-sm text-danger">This is over {MAX_LEAD_NOTES} characters. Strike some lines first.</p>}
        {!safetyOk && <p className="px-4 pb-3 text-xs text-ink-muted">Enter the safety events (0 if none): the shift cannot be signed without it.</p>}
        {error != null && <div className="px-4 pb-3"><ErrorNotice error={error} /></div>}
      </Card></FloorWork>
    </div>
  );
}
