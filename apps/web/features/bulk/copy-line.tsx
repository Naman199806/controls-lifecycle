"use client";
/**
 * Copy line to line (brief 261): PM plans, round checklists and stop reasons from one line to another. Pick the other line,
 * see every item as new, different, the same or not possible with what differs, tick what to copy, then copy. A controlled
 * round checklist, and a live plant's stop reasons, become a draft change request instead of a silent edit.
 */
import { useId, useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Select } from "@/components/ui/primitives";
import { getLine, listLines } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { useUndo } from "@/features/undo";
import { previewCopy, runCopy, type CopyPlan } from "./api";
import { changeText, copyText, COPY_LABEL, STATUS_WORDS, type CopyKind } from "./logic";

const TONE = { new: "success", differs: "accent", same: "neutral", blocked: "danger" } as const;

export function CopyLineDialog({ open, onOpenChange, fromLineId, kind: kind0 = "pm_plan", preselect, onDone }: {
  open: boolean; onOpenChange: (open: boolean) => void; fromLineId: string; kind?: CopyKind; preselect?: string[]; onDone?: () => void;
}) {
  const id = useId();
  const undoable = useUndo();
  const lines = useLoad(async () => { const l = await getLine(fromLineId); return { from: l, others: (await listLines(l.plant_id)).filter((x) => x.id !== fromLineId) }; }, [fromLineId]);
  const [kind, setKind] = useState<CopyKind>(kind0);
  const [to, setTo] = useState("");
  const [plan, setPlan] = useState<CopyPlan | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const noun = COPY_LABEL[kind].noun;

  const compare = async () => {
    setBusy(true); setError(null);
    try {
      const p = await previewCopy(kind, fromLineId, to);
      setPlan(p);
      const ok = p.items.filter((i) => i.status === "new" || i.status === "differs");
      const pre = preselect?.length ? ok.filter((i) => preselect.includes(i.key)) : ok;
      setPicked(new Set(pre.map((i) => i.key)));
    } catch (e) { setError(e); setPlan(null); } finally { setBusy(false); }
  };
  const copy = async () => {
    setBusy(true); setError(null);
    try {
      const r = await runCopy(kind, fromLineId, to, [...picked]);
      const target = lines.data?.others.find((l) => l.id === to)?.name ?? "the other line";
      undoable(r.how === "change_request"
        ? `Sent ${r.copied} ${r.copied === 1 ? noun.one : noun.many} to ${target} as a draft change request${r.changeRef ? ` (${r.changeRef})` : ""}. Nothing changes until it is approved.`
        : `Copied ${r.copied} ${r.copied === 1 ? noun.one : noun.many} to ${target}.`, async () => { /* a copy is taken back from the other line's own page */ });
      onOpenChange(false); onDone?.();
    } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const close = (next: boolean) => { if (!next) { setPlan(null); setError(null); } onOpenChange(next); };
  const toggle = (key: string) => setPicked((cur) => { const n = new Set(cur); if (n.has(key)) n.delete(key); else n.add(key); return n; });

  return (
    <Dialog open={open} onOpenChange={close} className="max-w-3xl" title={`Copy ${kind === "pm_plan" ? "the PM plan" : COPY_LABEL[kind].title.toLowerCase()} to another line`}
      description={plan ? "Tick what to copy. Nothing changes on the other line until you copy." : `From ${lines.data?.from.name ?? "this line"}. Pick the line it should go to, then compare.`}>
      {!plan ? (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (to) void compare(); }}>
          <label className="block text-sm font-medium text-ink" htmlFor={`${id}-kind`}>What to copy
            <Select id={`${id}-kind`} className="mt-1 block" value={kind} onChange={(e) => setKind(e.target.value as CopyKind)}>
              {(Object.keys(COPY_LABEL) as CopyKind[]).map((k) => <option key={k} value={k}>{COPY_LABEL[k].title}</option>)}
            </Select>
          </label>
          <label className="block text-sm font-medium text-ink" htmlFor={`${id}-to`}>Copy to
            <Select id={`${id}-to`} className="mt-1 block" value={to} onChange={(e) => setTo(e.target.value)}>
              <option value="">Choose a line…</option>
              {(lines.data?.others ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </label>
          {lines.data && lines.data.others.length === 0 && <p className="text-sm text-ink-muted">This plant has no other line yet.</p>}
          {error != null && <ErrorNotice error={error} />}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => close(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={!to || busy}>{busy ? "Comparing…" : "Compare"}</Button>
          </div>
        </form>
      ) : (
        <div className="space-y-3" data-testid="copy-preview">
          <p className="text-sm font-medium text-ink" role="status" data-testid="copy-summary">{copyText(plan.summary, noun)}</p>
          {plan.note && <p className="text-sm text-ink-muted">{plan.note}</p>}
          {plan.how === "change_request" && <p className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink" data-testid="copy-how">This one is controlled: copying sends a draft change request to the teams that approve it. Nothing changes until they do.</p>}
          <ul className="max-h-80 divide-y divide-line overflow-y-auto rounded-md border border-line" aria-label="Items to copy">
            {plan.items.map((i) => {
              const can = i.status === "new" || i.status === "differs";
              return (
                <li key={i.key} className="flex items-start gap-3 px-3 py-2 text-sm" data-testid="copy-item" data-status={i.status}>
                  <input type="checkbox" className="mt-1" disabled={!can} checked={picked.has(i.key)} onChange={() => toggle(i.key)} aria-label={`Copy ${i.label}`} />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2"><span className="font-medium text-ink">{i.label}</span><Badge tone={TONE[i.status]}>{STATUS_WORDS[i.status]}</Badge></div>
                    {i.why && <p className="text-ink-muted">{i.why}</p>}
                    {i.changes.map((c) => <p key={c.field} className="text-ink-muted">{changeText(c)}</p>)}
                  </div>
                </li>
              );
            })}
          </ul>
          {error != null && <ErrorNotice error={error} />}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setPlan(null)} disabled={busy}>Back</Button>
            <Button variant="primary" onClick={() => void copy()} disabled={busy || picked.size === 0}>{busy ? "Copying…" : `Copy ${picked.size} ${picked.size === 1 ? noun.one : noun.many}`}</Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
