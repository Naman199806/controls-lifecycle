"use client";
/** Write or change a round's checkpoints (brief 218). It is a controlled line-book section, so saving is a change
 *  request: nothing reaches the floor until the required teams approve it. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, cx } from "@/components/ui/primitives";
import { transport } from "../floor/api";
import { newId } from "../floor/logic";
import { book } from "../line-book/api";
import { emptyRow, rowProblem, rowsToContent, type TemplateRow } from "./logic";

const FIELD = "w-full min-h-11 rounded-md border border-ink/40 bg-surface px-2 text-sm text-ink focus:border-accent focus:outline-none";

export interface Editing { sectionId: string | null; title: string; rows: TemplateRow[] }

function Field({ label, children, wide }: { label: string; children: React.ReactNode; wide?: boolean }) {
  return <label className={cx("block text-xs font-semibold text-ink-muted", wide && "sm:col-span-2")}>{label}{children}</label>;
}

export function TemplateEditor({ lineId, machines, editing, onClose }: {
  lineId: string; machines: string[]; editing: Editing; onClose: () => void;
}) {
  const [title, setTitle] = useState(editing.title);
  const [rows, setRows] = useState<TemplateRow[]>(editing.rows.length ? editing.rows : [emptyRow()]);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [changeId, setChangeId] = useState<string | null>(null);

  const patch = (i: number, p: Partial<TemplateRow>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const move = (i: number, by: number) => setRows((r) => {
    const next = [...r];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    return next;
  });

  const submit = async () => {
    const filled = rows.filter((r) => r.check.trim());
    const bad = filled.map((r, i) => { const why = rowProblem(r); return why ? `Checkpoint ${i + 1}: ${why}` : null; }).find(Boolean);
    const why = !title.trim() ? "Give the round a name." : !filled.length ? "Add at least one checkpoint." : bad ?? (!reason.trim() ? "Say why: the approving teams read it first." : null);
    setProblem(why);
    if (why) return;
    setBusy(true);
    setError(null);
    try {
      let sectionId = editing.sectionId;
      if (!sectionId) sectionId = (await book.addSection((await book.linePage(lineId)).id, "rounds", title.trim())).id;
      const change = await book.propose(sectionId, { content: rowsToContent(rows) as never, title: title.trim(), reason: reason.trim(), submit: true });
      setChangeId(change.id);
    } catch (e) { setError(e); } finally { setBusy(false); }
  };

  const photo = async (i: number, file: File) => {
    setError(null);
    try { patch(i, { good_photo: (await transport.uploadPhoto(newId(), file)).photo_ref }); } catch (e) { setError(e); }
  };

  if (changeId) {
    return (
      <div role="status" data-testid="round-submitted" className="rounded-lg border border-success bg-success-soft p-4 text-sm">
        <p className="font-semibold">Sent for approval. The round reaches the floor once the required teams approve it.</p>
        <p className="mt-1 flex flex-wrap gap-4">
          <Link href={`/book/changes/${encodeURIComponent(changeId)}`} className="font-semibold underline">Open the change request</Link>
          <button type="button" className="font-semibold underline" onClick={onClose}>Back to rounds</button>
        </p>
      </div>
    );
  }

  return (
    <section aria-label="Round checkpoints" className="space-y-3 rounded-lg border border-ink/30 bg-surface p-3">
      <Field label="Round name"><input className={FIELD} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} /></Field>
      <ol className="space-y-3">
        {rows.map((r, i) => (
          <li key={i} data-testid="template-row" className="grid gap-2 rounded-md border border-ink/30 p-2 sm:grid-cols-4">
            <Field label={`Check ${i + 1}`} wide><input className={FIELD} value={r.check} maxLength={300} onChange={(e) => patch(i, { check: e.target.value })} /></Field>
            <Field label="Machine">
              <select className={FIELD} value={r.machine} onChange={(e) => patch(i, { machine: e.target.value })}>
                <option value="">Whole line</option>
                {machines.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            </Field>
            <Field label="Area"><input className={FIELD} value={r.area} maxLength={100} onChange={(e) => patch(i, { area: e.target.value })} /></Field>
            <Field label="Type">
              <select className={FIELD} value={r.type} onChange={(e) => patch(i, { type: e.target.value as TemplateRow["type"] })}>
                <option value="ok">OK / Not OK</option><option value="reading">Reading</option><option value="photo">Photo required</option><option value="choice">Choice</option>
              </select>
            </Field>
            {r.type === "reading" && (
              <>
                <Field label="Unit"><input className={FIELD} value={r.unit} maxLength={20} onChange={(e) => patch(i, { unit: e.target.value })} /></Field>
                <Field label="Lowest OK"><input className={FIELD} inputMode="decimal" value={r.min} onChange={(e) => patch(i, { min: e.target.value })} /></Field>
                <Field label="Highest OK"><input className={FIELD} inputMode="decimal" value={r.max} onChange={(e) => patch(i, { max: e.target.value })} /></Field>
              </>
            )}
            {r.type === "choice" && (
              <>
                <Field label="Choices (comma separated)" wide><input className={FIELD} value={r.choices} maxLength={300} onChange={(e) => patch(i, { choices: e.target.value })} /></Field>
                <Field label="Normal ones (first if empty)"><input className={FIELD} value={r.normal} maxLength={300} onChange={(e) => patch(i, { normal: e.target.value })} /></Field>
              </>
            )}
            <Field label="Photo of what good looks like" wide>
              <input type="file" accept="image/png,image/jpeg,image/webp" className="block w-full text-sm" onChange={(e) => { const f = e.target.files?.[0]; if (f) void photo(i, f); }} />
              {r.good_photo && <span className="text-success">Photo added</span>}
            </Field>
            <div className="flex items-end gap-2 sm:col-span-4">
              <Button onClick={() => move(i, -1)} disabled={i === 0} aria-label={`Move check ${i + 1} up`}>Up</Button>
              <Button onClick={() => move(i, 1)} disabled={i === rows.length - 1} aria-label={`Move check ${i + 1} down`}>Down</Button>
              <Button onClick={() => setRows((x) => x.filter((_, j) => j !== i))} disabled={rows.length === 1} aria-label={`Remove check ${i + 1}`}>Remove</Button>
            </div>
          </li>
        ))}
      </ol>
      <Button onClick={() => setRows((r) => [...r, emptyRow()])}>Add checkpoint</Button>
      <Field label="Why this change"><input className={FIELD} value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} /></Field>
      {problem && <p role="alert" className="text-sm font-semibold text-danger">{problem}</p>}
      {error != null && <ErrorNotice error={error} />}
      <div className="flex gap-2">
        <Button onClick={() => void submit()} disabled={busy}>Send for approval</Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </section>
  );
}
