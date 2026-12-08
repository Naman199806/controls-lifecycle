"use client";
/** Migration packages of a line: one card each (stacks on phones), riskiest first, with the parts, their cited
 *  successors and rule verdicts, where the cost comes from, and a form to enter an estimate. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Field, Input, StatusPill, cx } from "@/components/ui/primitives";
import { setEstimate } from "./api";
import { KIND_LABEL, VERDICT_TEXT, formatMoney, formatRange, placeOf, verdictTone } from "./logic";
import type { Estimate, LineRoadmap, Package, Plan, Range } from "./types";
import { PartChip } from "@/components/parts/part-chip";

function Place({ plan, pkg }: { plan: Plan | null; pkg: Package }) {
  const at = placeOf(plan, pkg.key);
  if (at.kind === "year") return <Badge tone="success">{`Planned ${at.year}`}</Badge>;
  if (at.kind === "unfunded") return <Badge tone="danger">Not funded</Badge>;
  if (at.kind === "needs_estimate") return <Badge tone="info">Needs a cost</Badge>;
  if (at.kind === "excluded") return <Badge>Excluded</Badge>;
  return null;
}

const BASIS: Record<Package["cost_basis"], string> = {
  catalog: "From catalog and storeroom prices",
  entered: "Entered estimate",
  missing: "No price yet",
};

function num(v: string): number | null {
  const n = Number(v.replace(/[,\s]/g, ""));
  return v.trim() === "" || !Number.isFinite(n) ? null : n;
}
function pair(lo: string, hi: string): Range | null | "bad" {
  if (lo.trim() === "" && hi.trim() === "") return null;
  const l = num(lo); const h = num(hi === "" ? lo : hi);
  if (l == null || h == null || l < 0 || h < l) return "bad";
  return { low: l, high: h };
}
const s = (r: Range | null | undefined, k: "low" | "high") => (r && r[k] != null ? String(r[k]) : "");

function EstimateForm({ lineId, pkg, estimate, onSaved, onCancel }: { lineId: string; pkg: Package; estimate?: Estimate;
  onSaved: (r: LineRoadmap) => void; onCancel: () => void }) {
  const [mode, setMode] = useState<"extra" | "whole">(estimate?.cost ? "whole" : "extra");
  const [lo, setLo] = useState(s(estimate?.cost ?? estimate?.extra_cost, "low"));
  const [hi, setHi] = useState(s(estimate?.cost ?? estimate?.extra_cost, "high"));
  const [hLo, setHLo] = useState(s(estimate?.downtime_hours, "low"));
  const [hHi, setHHi] = useState(s(estimate?.downtime_hours, "high"));
  const [note, setNote] = useState(estimate?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save(clear = false) {
    setError(null);
    const money = pair(lo, hi); const hours = pair(hLo, hHi);
    if (!clear && (money === "bad" || hours === "bad")) { setError(new Error("Give numbers, 0 or more, with low not above high")); return; }
    setBusy(true);
    try {
      const body = clear ? null : {
        cost: mode === "whole" ? (money as Range | null) : null,
        extra_cost: mode === "extra" ? (money as Range | null) : null,
        downtime_hours: hours as Range | null, note: note.trim() || null,
      };
      onSaved(await setEstimate(lineId, pkg.key, body));
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <form className="mt-3 space-y-3 rounded-md border border-line bg-surface-sunken p-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <fieldset className="flex flex-wrap gap-4 text-sm">
        <legend className="mb-1 text-xs font-medium text-ink">What you are entering</legend>
        <label className="inline-flex min-h-10 items-center gap-2"><input type="radio" checked={mode === "extra"} onChange={() => setMode("extra")} />
          Extra cost on top of prices (labour, engineering)</label>
        <label className="inline-flex min-h-10 items-center gap-2"><input type="radio" checked={mode === "whole"} onChange={() => setMode("whole")} />
          Whole package cost (a quote)</label>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Field label={mode === "whole" ? "Cost, low" : "Extra cost, low"}><Input inputMode="decimal" className="tabular-nums" value={lo} onChange={(e) => setLo(e.target.value)} /></Field>
        <Field label={mode === "whole" ? "Cost, high" : "Extra cost, high"}><Input inputMode="decimal" className="tabular-nums" value={hi} onChange={(e) => setHi(e.target.value)} placeholder="same as low" /></Field>
        <Field label="Cutover hours, low"><Input inputMode="decimal" className="tabular-nums" value={hLo} onChange={(e) => setHLo(e.target.value)} placeholder={String(pkg.downtime_hours.low ?? "")} /></Field>
        <Field label="Cutover hours, high"><Input inputMode="decimal" className="tabular-nums" value={hHi} onChange={(e) => setHHi(e.target.value)} placeholder={String(pkg.downtime_hours.high ?? "")} /></Field>
        <Field label="Where the number comes from"><Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="Quote IQ-2207" /></Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}>{busy ? "Saving…" : "Save estimate"}</Button>
        {estimate && <Button variant="ghost" disabled={busy} onClick={() => void save(true)}>Use prices and defaults</Button>}
        <Button variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button>
      </div>
      {error != null && <ErrorNotice error={error} />}
    </form>
  );
}

function Parts({ pkg }: { pkg: Package }) {
  return (
    <ul className="divide-y divide-line rounded-md border border-line">
      {pkg.parts.map((p) => (
        <li key={`${p.device_name}-${p.catalog_number}`} className="grid gap-2 px-3 py-2 text-sm md:grid-cols-[minmax(0,1.1fr)_minmax(0,1.4fr)_minmax(0,1fr)]">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <PartChip catalog={p.catalog_number} alternate={p.successor?.catalog_number ?? null} />
              <StatusPill status={p.lifecycle_status} />
            </div>
            <div className="text-xs text-ink-muted">{p.device_name}{p.slot != null ? ` · slot ${p.slot}` : ""}{p.is_controller ? " · controller" : ""}
              {p.lifecycle_source && <> · <a className="underline-offset-2 hover:underline" href={p.lifecycle_source} target="_blank" rel="noreferrer">lifecycle source</a></>}</div>
          </div>
          <div className="min-w-0">
            {p.successor ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-ink-muted">Successor</span><PartChip catalog={p.successor.catalog_number} />
                  <Badge>{KIND_LABEL[p.successor.kind]}</Badge>
                </div>
                <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs">
                  {p.verdict && <Badge tone={verdictTone(p.verdict.result)}>{`${p.verdict.label}: ${VERDICT_TEXT[p.verdict.result] ?? p.verdict.result}`}</Badge>}
                  <a className="text-ink-muted underline-offset-2 hover:underline" href={p.successor.source} target="_blank" rel="noreferrer">successor source</a>
                  {p.verdict?.citations[0] && <a className="text-ink-muted underline-offset-2 hover:underline" href={p.verdict.citations[0].source_url} target="_blank" rel="noreferrer">rule {p.verdict.citations[0].rule_id}</a>}
                </div>
              </>
            ) : <span className="text-xs text-ink-muted">No cited successor yet: choose one before ordering</span>}
          </div>
          <div className="text-xs text-ink-muted md:text-right">
            <div className="tabular-nums text-ink">{p.price ? formatMoney(p.price.amount) : "No price"}</div>
            {p.price && <div>{p.price.source}</div>}
            <div className="tabular-nums">Risk {p.risk_before} → {p.risk_after}</div>
          </div>
        </li>
      ))}
    </ul>
  );
}

export function PackageCard({ lineId, pkg, plan, estimate, onSaved }: { lineId: string; pkg: Package; plan: Plan | null;
  estimate?: Estimate; onSaved: (r: LineRoadmap) => void }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  return (
    <article id={pkg.key} className="scroll-mt-24 rounded-lg border border-line bg-surface shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-ink">{pkg.label}</h3>
          <p className="mt-0.5 text-xs text-ink-muted">{pkg.parts.length} part{pkg.parts.length === 1 ? "" : "s"} · {pkg.family} rack {pkg.rack}
            {pkg.failures > 0 && ` · ${pkg.failures} failure work order${pkg.failures === 1 ? "" : "s"}, ${formatMoney(pkg.failure_downtime_minutes / 60)} h down`}</p>
        </div>
        <Place plan={plan} pkg={pkg} />
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 border-t border-line px-4 py-3 text-sm sm:grid-cols-4">
        <div><dt className="text-xs text-ink-muted">Cost (est.)</dt><dd className="font-medium tabular-nums text-ink">{formatRange(pkg.cost)}</dd>
          <dd className={cx("text-xs", pkg.cost_basis === "missing" ? "text-danger" : "text-ink-faint")}>{BASIS[pkg.cost_basis]}</dd></div>
        <div><dt className="text-xs text-ink-muted">Cutover downtime</dt><dd className="font-medium tabular-nums text-ink">{formatRange(pkg.downtime_hours, "h")}</dd>
          <dd className="text-xs text-ink-faint">{pkg.downtime_basis === "entered" ? "Entered" : "Default by successor kind"}</dd></div>
        <div><dt className="text-xs text-ink-muted">Risk now → after</dt><dd className="font-medium tabular-nums text-ink">{pkg.risk_before} → {pkg.risk_after}</dd>
          <dd className="text-xs text-ink-faint">{pkg.risk_reduction} points removed</dd></div>
        <div><dt className="text-xs text-ink-muted">Risk removed per 1,000</dt><dd className="font-medium tabular-nums text-ink">{pkg.value != null ? pkg.value.toFixed(1) : "—"}</dd>
          <dd className="text-xs text-ink-faint">Planner ranks by this</dd></div>
      </dl>
      <div className="flex flex-wrap gap-2 border-t border-line px-4 py-2">
        <Button size="sm" variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide parts and sources" : "Show parts and sources"}</Button>
        <Button size="sm" variant={pkg.cost_basis === "missing" ? "primary" : "ghost"} onClick={() => setEditing(!editing)}>
          {estimate ? "Edit estimate" : pkg.cost_basis === "missing" ? "Enter a cost" : "Add an estimate"}</Button>
      </div>
      {(open || editing) && (
        <div className="space-y-3 border-t border-line px-4 py-3">
          {open && <>
            <Parts pkg={pkg} />
            {pkg.cost_sources.length > 0 && <p className="text-xs text-ink-muted">Cost from: {pkg.cost_sources.join("; ")}</p>}
            {pkg.cost_missing.length > 0 && <p className="text-xs text-danger">No price for {pkg.cost_missing.join(", ")}: enter a cost to plan this package.</p>}
            {pkg.prevents.length > 0 && <p className="text-xs text-ink-muted">Failure work orders this package retires: {pkg.prevents.join("; ")}</p>}
          </>}
          {editing && <EstimateForm lineId={lineId} pkg={pkg} estimate={estimate} onCancel={() => setEditing(false)}
            onSaved={(r) => { setEditing(false); onSaved(r); }} />}
        </div>
      )}
    </article>
  );
}
