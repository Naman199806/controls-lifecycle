"use client";
/**
 * One-screen mapping review (brief 281): the tags the PLC program points to for each machine, with the rung or
 * comment each came from. Accept all, fix the few, save. Suggestions are fixed rules; a person confirms; a 10-minute
 * live watch can contradict a suggestion. Read-only: this only names addresses the collector will READ.
 */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Input, Select } from "@/components/ui/primitives";
import { Notice } from "@/features/tenants/settings-ui";
import { useLoad } from "@/features/plants/use-load";
import { getMappingChecks, getProgramSuggestions, saveMap } from "./api";
import {
  CHECK_TEXT, PROGRAM_ROLES, acceptAll, chosen, evidenceLines, reviewProblems, reviewRows, roleText, statusOf, summary,
  toMapItems, toSignalMapToml, type ReviewRow,
} from "./program-logic";
import type { Connection, MachineChecks, ProgramSuggestions } from "./types";

export function ProgramMapping({ c, machines, onSaved }: {
  c: Connection; machines: { id: string; name: string }[]; onSaved: () => void;
}) {
  const data = useLoad(async () => {
    const s = await getProgramSuggestions(c.id);
    return s && s.machines.some((m) => Object.keys(m.roles).length) ? { s, checks: await getMappingChecks(c.id) } : null;
  }, [c.id]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return null;                                  // no program uploaded yet: the name-based editor below still works
  return <Review key={c.id} c={c} machines={machines} s={data.data.s} initialChecks={data.data.checks} onSaved={onSaved} />;
}

function Review({ c, machines, s, initialChecks, onSaved }: {
  c: Connection; machines: { id: string; name: string }[]; s: ProgramSuggestions; initialChecks: MachineChecks | null; onSaved: () => void;
}) {
  const [rows, setRows] = useState<ReviewRow[]>(() => reviewRows(s).map((r) => ({
    ...r, machine_id: r.machine_id || machines.find((m) => m.name.toLowerCase() === r.machine.toLowerCase())?.id || "",
  })));
  const [checks, setChecks] = useState<MachineChecks | null>(initialChecks);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const problems = reviewProblems(rows, checks);
  const sum = summary(rows);
  const set = (key: string, patch: Partial<ReviewRow>) => { setSaved(false); setRows(rows.map((r) => (r.key === key ? { ...r, ...patch } : r))); };
  const machineNames = [...new Set(rows.map((r) => r.machine))];

  async function save() {
    setBusy(true); setError(null);
    try {
      const items = toMapItems(rows);
      if (items.length) await saveMap(c.id, items);
      const blob = new Blob([toSignalMapToml(rows)], { type: "text/plain" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = "signal-map.toml"; a.click();
      URL.revokeObjectURL(a.href);
      setSaved(true); onSaved();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="Tags found in the PLC program"
        subtitle={`${sum.suggested} suggestions for ${sum.machines} machine${sum.machines === 1 ? "" : "s"} from ${s.source}. Each shows where it came from. Nothing is used until you accept it.`} />
      <div className="space-y-4 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" onClick={() => { setSaved(false); setRows(acceptAll(rows, checks)); }}>Accept all</Button>
          <Button onClick={() => { setSaved(false); setRows(rows.map((r) => ({ ...r, include: false }))); }}>Clear</Button>
          <Button onClick={async () => { try { setChecks(await getMappingChecks(c.id)); } catch (e) { setError(e); } }}>Refresh live check</Button>
          <span className="text-sm text-ink-muted" aria-live="polite">{sum.included} of {sum.suggested} accepted</span>
        </div>
        {!checks && <Notice tone="info">Live check not run yet. On the collector host, run <code>python -m collector.mapping watch</code> for 10 minutes to confirm these against real values.</Notice>}
        {s.warnings.map((w) => <Notice key={w} tone="accent">{w}</Notice>)}
        {machineNames.map((name) => {
          const mrows = rows.filter((r) => r.machine === name);
          const mc = checks?.[name];
          return (
            <section key={name} aria-label={`Signals for ${name}`} className="rounded-lg border border-line">
              <header className="flex flex-wrap items-center gap-3 border-b border-line px-3 py-2">
                <h3 className="font-semibold text-ink">{name}</h3>
                <Select aria-label={`Plant machine for ${name}`} className="h-9 min-w-44" value={mrows[0].machine_id}
                  onChange={(e) => { setSaved(false); setRows(rows.map((r) => (r.machine === name ? { ...r, machine_id: e.target.value } : r))); }}>
                  <option value="">Not tied to a machine</option>{machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                </Select>
                {mc && <Badge tone={CHECK_TEXT[mc.status].tone}>{CHECK_TEXT[mc.status].label}</Badge>}
              </header>
              <ul className="divide-y divide-line">
                {PROGRAM_ROLES.map((p) => mrows.find((r) => r.role === p.role)).filter((r): r is ReviewRow => !!r).map((r) => {
                  const cand = chosen(r);
                  const st = statusOf(checks, r);
                  const reasons = checks?.[r.machine]?.roles[r.role]?.reasons ?? [];
                  return (
                    <li key={r.key} className="space-y-1.5 px-3 py-2.5">
                      <div className="flex flex-wrap items-center gap-3">
                        <label className="flex min-h-10 items-center gap-2">
                          <input type="checkbox" className="h-5 w-5 accent-accent" checked={r.include}
                            aria-label={`Use ${roleText(r.role)} for ${r.machine}`} onChange={(e) => set(r.key, { include: e.target.checked })} />
                          <span className="w-36 font-medium text-ink">{roleText(r.role)}</span>
                        </label>
                        <Select aria-label={`Tag for ${roleText(r.role)} on ${r.machine}`} className="h-10 min-w-56 flex-1 font-mono text-xs"
                          value={r.choice} onChange={(e) => set(r.key, { choice: e.target.value })}>
                          {r.candidates.map((x) => <option key={x.address} value={x.address}>{x.tag}{x.data_type ? ` (${x.data_type})` : ""}</option>)}
                        </Select>
                        {r.role === "good_count" && <Input aria-label={`Ideal cycle time for ${r.machine}`} className="h-10 w-28" inputMode="decimal"
                          placeholder="Cycle, s" value={r.ideal_cycle_seconds} onChange={(e) => set(r.key, { ideal_cycle_seconds: e.target.value })} />}
                        {st && <Badge tone={CHECK_TEXT[st].tone}>{CHECK_TEXT[st].label}</Badge>}
                      </div>
                      {cand && (
                        <details className="text-xs text-ink-muted" open={st === "flagged"}>
                          <summary className="cursor-pointer">Why this tag{cand.polarity === "true_means_ok" ? " · on means circuit healthy" : cand.polarity === "true_means_stopped" ? " · on means pressed" : ""}</summary>
                          <ul className="mt-1 list-disc space-y-0.5 pl-5">
                            {evidenceLines(cand).map((l) => <li key={l}>{l}</li>)}
                            {cand.notes.map((n) => <li key={n} className="text-ink">{n}</li>)}
                          </ul>
                        </details>
                      )}
                      {reasons.map((x) => <p key={x} className="text-xs text-danger">{x}</p>)}
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
        {problems.length > 0 && rows.some((r) => r.include) && <Notice tone="accent">{problems.join(" ")}</Notice>}
        {error != null && <ErrorNotice error={error} />}
        {saved && <Notice tone="info">Saved. The file signal-map.toml was downloaded: put it next to the collector config and set <code>signal_map_file = &quot;signal-map.toml&quot;</code>.</Notice>}
        <div className="flex justify-end">
          <Button variant="primary" disabled={busy || problems.length > 0} onClick={save}>{busy ? "Saving" : `Save ${sum.included} signals`}</Button>
        </div>
      </div>
    </Card>
  );
}
