"use client";
/** Line roadmap body: headline tiles, the scenarios (plan, charts, decision, board pack, compare) and the migration
 *  packages they schedule. Every number on it comes from rules.roadmap on the API. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, EmptyState, Stat, cx } from "@/components/ui/primitives";
import { compareScenarios } from "./api";
import { formatRange, primaryScenario } from "./logic";
import { PackageCard } from "./package-list";
import { CompareTable, ScenarioForm, ScenarioView, StatusBadge } from "./scenario-panel";
import type { CompareResult, LineRoadmap, Scenario } from "./types";

export function RoadmapView({ data, onData }: { data: LineRoadmap; onData: (d: LineRoadmap) => void }) {
  const [selected, setSelected] = useState<string | null>(() => primaryScenario(data.scenarios)?.id ?? null);
  const [mode, setMode] = useState<"view" | "new" | "edit" | "compare">(data.scenarios.length ? "view" : "new");
  const [cmp, setCmp] = useState<CompareResult | null>(null);
  const [cmpError, setCmpError] = useState<unknown>(null);
  const current = data.scenarios.find((s) => s.id === selected) ?? null;
  const pk = data.packages;
  const parts = pk.packages.flatMap((p) => p.parts);
  const needsCost = pk.packages.filter((p) => p.cost == null).length;

  function openCompare() {
    if (mode === "compare") { setMode("view"); return; }
    setMode("compare"); setCmp(null); setCmpError(null);
    compareScenarios(data.line_id, data.scenarios.slice(-4).map((s) => s.id)).then(setCmp, setCmpError);
  }

  function put(s: Scenario) {
    const exists = data.scenarios.some((x) => x.id === s.id);
    onData({ ...data, scenarios: exists ? data.scenarios.map((x) => (x.id === s.id ? s : x)) : [...data.scenarios, s] });
    setSelected(s.id); setMode("view");
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Stat label="Line risk now" tone="accent" value={pk.risk_now} hint={`Points from rules.risk · weights ${pk.weights_version}`} />
        <Stat label="Migration packages" value={pk.packages.length} hint={`${parts.length} end of life or discontinued parts`} />
        <Stat label="Packages without a cost" tone={needsCost ? "danger" : undefined} value={needsCost} hint={needsCost ? "Enter a quote to plan them" : "Every package is priced"} />
        <Stat label="Cost of all packages (est.)" value={pk.packages.length && !needsCost ? formatRange({
          low: pk.packages.reduce((n, p) => n + (p.cost?.low ?? 0), 0), high: pk.packages.reduce((n, p) => n + (p.cost?.high ?? 0), 0),
        }) : "—"} hint={needsCost ? "Some packages have no cost yet" : "Before any budget cap"} />
      </div>

      {pk.packages.length === 0 ? (
        <EmptyState title="No end of life or discontinued parts on this line"
          body="Packages appear here once the line's machines have devices with a confirmed lifecycle record. Import a PLC project on a machine, then check its lifecycle."
          action={<Link className="text-sm font-medium text-ink underline-offset-2 hover:underline" href={`/lines/${encodeURIComponent(data.line_id)}`}>Open the line&apos;s machines</Link>} />
      ) : (
        <>
          <section aria-labelledby="scenarios-h" className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="scenarios-h" className="text-sm font-semibold text-ink">Scenarios</h2>
              <div className="flex flex-wrap gap-2">
                {data.scenarios.length >= 2 && <Button size="sm" variant={mode === "compare" ? "primary" : "secondary"} onClick={openCompare}>Compare side by side</Button>}
                <Button size="sm" variant={mode === "new" ? "primary" : "secondary"} onClick={() => setMode(mode === "new" ? "view" : "new")}>New scenario</Button>
              </div>
            </div>
            {data.scenarios.length > 0 && (
              <div role="tablist" aria-label="Scenarios" className="flex gap-1 overflow-x-auto border-b border-line">
                {data.scenarios.map((s) => {
                  const on = s.id === selected && (mode === "view" || mode === "edit");
                  return (
                    <button key={s.id} role="tab" aria-selected={on} type="button" onClick={() => { setSelected(s.id); setMode("view"); }}
                      className={cx("-mb-px inline-flex h-10 shrink-0 items-center gap-2 border-b-2 px-3 text-sm font-medium",
                        on ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
                      {s.name}<StatusBadge status={s.status} />
                    </button>
                  );
                })}
              </div>
            )}
            {mode === "new" && (
              <Card><CardHeader title="New scenario" subtitle="Yearly budget caps and the packages that must happen; the planner orders the rest" />
                <ScenarioForm lineId={data.line_id} packages={pk.packages} startYear={data.default_start_year} onSaved={put}
                  onCancel={data.scenarios.length ? () => setMode("view") : undefined} /></Card>
            )}
            {mode === "compare" && (cmpError != null ? <ErrorNotice error={cmpError} /> : cmp ? <CompareTable result={cmp} />
              : <p className="text-sm text-ink-muted">Comparing…</p>)}
            {mode === "edit" && current && (
              <Card><CardHeader title={`Edit ${current.name}`} subtitle="Saving re-plans it; the old summary is cleared" />
                <ScenarioForm lineId={data.line_id} packages={pk.packages} startYear={data.default_start_year} initial={current}
                  onSaved={put} onCancel={() => setMode("view")} /></Card>
            )}
            {mode === "view" && current && (
              <>
                {current.status === "draft" && <div><Button size="sm" variant="ghost" onClick={() => setMode("edit")}>Edit budgets and packages</Button></div>}
                <ScenarioView scenario={current} packages={pk.packages} onChange={put} />
              </>
            )}
          </section>

          <section aria-labelledby="packages-h" className="space-y-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 id="packages-h" className="text-sm font-semibold text-ink">Migration packages</h2>
              <span className="text-xs text-ink-muted">Grouped by machine, rack and product family · riskiest first{current ? ` · placed by ${current.name}` : ""}</span>
            </div>
            {pk.packages.map((p) => (
              <PackageCard key={p.key} lineId={data.line_id} pkg={p} plan={current?.plan ?? null}
                estimate={data.estimates.find((e) => e.package_key === p.key)} onSaved={onData} />
            ))}
          </section>
        </>
      )}
    </div>
  );
}
