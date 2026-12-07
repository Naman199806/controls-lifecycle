"use client";
import { useState, type FormEvent } from "react";
import { checkReplacement, planMigration } from "@/lib/api";
import type { Device, RankedOption, VerdictResult } from "@/lib/types";
import { MarkdownView } from "./markdown-view";
import { citationMap, parseCandidates, sortRanked, successorsFor } from "./mock-migration";

const BADGE: Record<VerdictResult, { label: string; cls: string }> = {
  compatible: { label: "Compatible", cls: "border-green-800 bg-green-50 text-green-800" },
  not_compatible: { label: "Not compatible", cls: "border-red-800 bg-red-50 text-red-800" },
  needs_review: { label: "Needs review", cls: "border-amber-800 bg-amber-50 text-amber-800" },
};

export const VERDICT_NOTE = "Verdict comes from cited rules; the plan text is AI-written and cannot change a verdict.";

interface Outcome { ranked: RankedOption[]; plan: string | null; warnings: string[] }

/** Deterministic fallback: rule-engine verdict per candidate, ranked without AI. */
async function fallbackRanking(device: Device, candidates: string[]): Promise<RankedOption[]> {
  const opts = await Promise.all(candidates.map(async (c) => ({
    candidate: c, spares: 0, program_refs: [], verdict: await checkReplacement(device, { catalog_number: c }),
  })));
  return sortRanked(opts);
}

export function MigrationPlanner({ device }: { device: Device }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(() => successorsFor(device.catalog_number).join(", "));
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<Outcome | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const candidates = parseCandidates(text);
    if (!candidates.length) return;
    setBusy(true); setError(null); setOut(null);
    try {
      let res: Outcome;
      try {
        const r = await planMigration({ installed: device, candidates: candidates.map((c) => ({ catalog_number: c })) });
        const warnings = r.warnings ?? [];
        res = warnings.length || !r.plan_markdown.trim()
          ? { ranked: r.ranked.length ? r.ranked : await fallbackRanking(device, candidates), plan: null, warnings }
          : { ranked: r.ranked, plan: r.plan_markdown, warnings };
      } catch {
        res = { ranked: await fallbackRanking(device, candidates), plan: null, warnings: [] };
      }
      setOut(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rank candidates.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="migration-plan" className="max-w-3xl border border-slate-300 bg-white p-3">
      <div className="flex items-center justify-between gap-2">
        <h2 id="migration-plan" className="font-semibold">Migration plan</h2>
        {!open && (
          <button type="button" onClick={() => setOpen(true)} className="border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200">
            Plan migration
          </button>
        )}
      </div>
      {open && (
        <form onSubmit={onSubmit} className="mt-3 grid gap-2">
          <label className="grid gap-1">
            <span className="text-slate-500">Candidate catalog numbers (comma or one per line)</span>
            <textarea rows={3} className="w-full border border-slate-400 bg-white px-2 py-1 font-mono" value={text}
              onChange={(e) => setText(e.target.value)} />
          </label>
          <div>
            <button type="submit" disabled={busy || !parseCandidates(text).length} className="border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200 disabled:opacity-50">
              {busy ? "Planning…" : "Rank candidates"}
            </button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="mt-3 text-red-800">{error}</p>}
      {out && (
        <div className="mt-3 grid gap-3" aria-live="polite">
          <p className="text-slate-600">{VERDICT_NOTE}</p>
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-slate-300 text-slate-500">
                <th className="py-1 pr-2">Candidate</th><th className="py-1 pr-2">Verdict</th>
                <th className="py-1 pr-2 text-right">Spares</th><th className="py-1 text-right">Program refs</th>
              </tr>
            </thead>
            <tbody>
              {out.ranked.map((r) => {
                const b = BADGE[r.verdict.result];
                return (
                  <tr key={r.candidate} className="border-b border-slate-200">
                    <td className="py-1 pr-2 font-mono">{r.candidate}</td>
                    <td className="py-1 pr-2"><span className={`inline-block border px-2 py-0.5 font-semibold ${b.cls}`}>{b.label}</span></td>
                    <td className="py-1 pr-2 text-right">{r.spares}</td>
                    <td className="py-1 text-right">{r.program_refs?.length ?? 0}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {out.plan ? (
            <div className="border-t border-slate-200 pt-2">
              <h3 className="font-semibold">Plan (AI-written)</h3>
              <MarkdownView md={out.plan} citations={citationMap(out.ranked)} />
            </div>
          ) : (
            <div className="border border-amber-800 bg-amber-50 p-2 text-amber-900">
              <p className="font-semibold">AI plan unavailable</p>
              <p>Showing the deterministic ranking from the rule engine only.</p>
              {out.warnings.length > 0 && <ul className="ml-5 list-disc">{out.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
