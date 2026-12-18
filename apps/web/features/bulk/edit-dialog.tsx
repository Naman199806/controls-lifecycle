"use client";
/**
 * Change many rows at once (brief 261): pick what to change, see each row before and after (and what is left alone, and why),
 * then apply, with a 10-second Undo that really reverts on the server. One dialog for tickets, PM tasks and machines; each
 * list brings its own fields and its own preview and apply. A preview writes nothing.
 */
import { useId, useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Input, Select } from "@/components/ui/primitives";
import { useUndo } from "@/features/undo";
import type { ApplyResult } from "./api";
import { changeText, resultText, summaryText, type EditPlan } from "./logic";

export interface FieldDef {
  key: string;
  label: string;
  kind: "number" | "select" | "date" | "text";
  options?: { value: string; label: string }[];
  min?: number;
  max?: number;
  /** A "none" choice that clears the field (select) or a clear box (date). */
  clearLabel?: string;
  hint?: string;
}
export interface EditTarget {
  title: string;
  noun: { one: string; many: string };
  count: number;
  fields: FieldDef[];
  /** `values` hold only the fields that are switched on; a cleared field is null. */
  preview: (values: Record<string, unknown>) => Promise<EditPlan>;
  apply: (values: Record<string, unknown>) => Promise<ApplyResult>;
}

const CLEAR = "__none__";

function valueOf(f: FieldDef, raw: string): { ok: boolean; value?: unknown } {
  if (f.kind === "select") return raw === "" ? { ok: false } : { ok: true, value: raw === CLEAR ? null : raw };
  if (f.kind === "number") {
    const n = Number(raw);
    return raw.trim() !== "" && Number.isInteger(n) && n >= (f.min ?? 1) && n <= (f.max ?? 1_000_000) ? { ok: true, value: n } : { ok: false };
  }
  if (f.kind === "date") return raw === CLEAR ? { ok: true, value: null } : raw ? { ok: true, value: raw } : { ok: false };
  return raw.trim() ? { ok: true, value: raw.trim() } : { ok: false };
}

export function BulkEditDialog({ open, onOpenChange, target, onDone }: {
  open: boolean; onOpenChange: (open: boolean) => void; target: EditTarget; onDone?: () => void;
}) {
  const id = useId();
  const undoable = useUndo();
  const [on, setOn] = useState<Set<string>>(new Set());
  const [raw, setRaw] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<{ plan: EditPlan; values: Record<string, unknown> } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const parsed = target.fields.filter((f) => on.has(f.key)).map((f) => ({ f, v: valueOf(f, raw[f.key] ?? "") }));
  const ready = parsed.length > 0 && parsed.every((p) => p.v.ok);
  const values = () => Object.fromEntries(parsed.map((p) => [p.f.key, p.v.value]));
  const close = (next: boolean) => { if (!next) { setPlan(null); setError(null); } onOpenChange(next); };

  const doPreview = async () => {
    setBusy(true); setError(null);
    try { const v = values(); setPlan({ plan: await target.preview(v), values: v }); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const doApply = async () => {
    if (!plan) return;
    setBusy(true); setError(null);
    try {
      const r = await target.apply(plan.values);
      const text = resultText(r.changed, r.skipped.length, target.noun);
      if (r.undo) { const undo = r.undo; undoable(text, async () => { await undo(); onDone?.(); }); }
      else undoable(text, async () => { /* nothing changed: nothing to undo */ });
      setPlan(null); setOn(new Set()); setRaw({});
      onOpenChange(false); onDone?.();
    } catch (e) { setError(e); } finally { setBusy(false); }
  };

  const p = plan?.plan;
  return (
    <Dialog open={open} onOpenChange={close} title={`Change ${target.count} ${target.count === 1 ? target.noun.one : target.noun.many}`}
      description={plan ? "Check what will change. Nothing is saved until you apply." : "Tick what to change. Everything you leave unticked stays as it is."}
      className="max-w-3xl">
      {!plan ? (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (ready) void doPreview(); }} data-testid="bulk-edit-form">
          {target.fields.map((f) => {
            const fid = `${id}-${f.key}`;
            const checked = on.has(f.key);
            return (
              <fieldset key={f.key} className="rounded-md border border-line p-3">
                <legend className="sr-only">{f.label}</legend>
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex min-h-11 items-center gap-2 text-sm font-medium text-ink md:min-h-0">
                    <input type="checkbox" checked={checked} onChange={(e) => setOn((cur) => { const n = new Set(cur); if (e.target.checked) n.add(f.key); else n.delete(f.key); return n; })} />
                    Change {f.label.toLowerCase()}
                  </label>
                  <span className="sr-only" id={`${fid}-label`}>{f.label}</span>
                  {f.kind === "select" && (
                    <Select aria-labelledby={`${fid}-label`} disabled={!checked} value={raw[f.key] ?? ""} onChange={(e) => setRaw({ ...raw, [f.key]: e.target.value })}>
                      <option value="">Choose…</option>
                      {(f.options ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                      {f.clearLabel && <option value={CLEAR}>{f.clearLabel}</option>}
                    </Select>
                  )}
                  {f.kind === "number" && <Input type="number" inputMode="numeric" min={f.min ?? 1} max={f.max} aria-labelledby={`${fid}-label`} disabled={!checked} className="w-28"
                    value={raw[f.key] ?? ""} onChange={(e) => setRaw({ ...raw, [f.key]: e.target.value })} />}
                  {f.kind === "date" && (
                    <>
                      <Input type="date" aria-labelledby={`${fid}-label`} disabled={!checked || raw[f.key] === CLEAR} value={raw[f.key] === CLEAR ? "" : raw[f.key] ?? ""} onChange={(e) => setRaw({ ...raw, [f.key]: e.target.value })} />
                      {f.clearLabel && <label className="flex items-center gap-1.5 text-sm text-ink-muted"><input type="checkbox" disabled={!checked} checked={raw[f.key] === CLEAR} onChange={(e) => setRaw({ ...raw, [f.key]: e.target.checked ? CLEAR : "" })} />{f.clearLabel}</label>}
                    </>
                  )}
                  {f.kind === "text" && <Input aria-labelledby={`${fid}-label`} disabled={!checked} maxLength={30} className="w-40" value={raw[f.key] ?? ""} onChange={(e) => setRaw({ ...raw, [f.key]: e.target.value })} />}
                </div>
                {f.hint && <p className="mt-1 text-xs text-ink-muted">{f.hint}</p>}
              </fieldset>
            );
          })}
          {error != null && <ErrorNotice error={error} />}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => close(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={!ready || busy}>{busy ? "Checking…" : "Preview changes"}</Button>
          </div>
        </form>
      ) : p && (
        <div className="space-y-3" data-testid="bulk-preview">
          <p className="text-sm font-medium text-ink" role="status" data-testid="bulk-preview-summary">{summaryText(p.summary, target.noun)}</p>
          {Object.values(p.blocked).map((m) => <p key={m} className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink" data-testid="bulk-blocked">{m}</p>)}
          <ul className="max-h-72 divide-y divide-line overflow-y-auto rounded-md border border-line" aria-label="What will change">
            {p.rows.filter((r) => !r.skipped && r.changes.length).map((r) => (
              <li key={r.id} className="px-3 py-2 text-sm" data-testid="bulk-preview-row">
                <span className="font-medium text-ink">{r.label}</span>
                <ul className="mt-0.5 text-ink-muted">{r.changes.map((c) => <li key={c.field}>{changeText(c)}</li>)}</ul>
              </li>
            ))}
            {p.summary.will_change === 0 && <li className="px-3 py-2 text-sm text-ink-muted">Nothing would change.</li>}
          </ul>
          {p.skipped.length > 0 && (
            <div data-testid="bulk-skipped">
              <h3 className="text-sm font-semibold text-ink">Left alone</h3>
              <ul className="mt-1 max-h-32 space-y-1 overflow-y-auto text-sm text-ink-muted">{p.skipped.map((s) => <li key={s.id}><span className="font-medium text-ink">{s.label}</span>: {s.message}</li>)}</ul>
            </div>
          )}
          {error != null && <ErrorNotice error={error} />}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setPlan(null)} disabled={busy}>Back</Button>
            <Button variant="primary" onClick={() => void doApply()} disabled={busy || p.summary.will_change === 0}>
              {busy ? "Applying…" : `Apply to ${p.summary.will_change} ${p.summary.will_change === 1 ? target.noun.one : target.noun.many}`}
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
