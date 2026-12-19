"use client";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Skeleton, StatusPill } from "@/components/ui/primitives";
import type { Machine } from "@/lib/types";
import { hasOwnScore, ownLifecycle, type EquipmentRisk } from "./machine-risk";
import type { OwnRisk } from "./machine-risk-api";
import { BandBadge } from "./risk-summary";
import { PartChip } from "@/components/parts/part-chip";
import { SparetechFacts } from "@/features/partners/sparetech-facts";
import { NamedTable } from "@/components/ui/named-table";

const FACTOR_LABEL: Record<string, string> = {
  lifecycle: "Model lifecycle", key_parts: "Key spare parts", downtime_cost: "Downtime cost",
  failure_frequency: "Failures", failure_downtime: "Failure downtime", criticality: "Criticality", cap: "Cap",
};

function fmtTime(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

/** Compact "Whole machine: pill + score" for the page header, so it sits next to the parts table at any width. */
export function MachineRiskInline({ risk }: { risk: OwnRisk | null | undefined }) {
  const eq = risk?.equipment;
  if (!eq) return null;
  return (
    <span className="flex flex-wrap items-center gap-2" data-testid="machine-own-risk">
      <span className="text-xs font-medium text-ink">Whole machine</span>
      <StatusPill status={ownLifecycle(eq)} />
      <BandBadge band={eq.band} score={eq.score} />
      {risk?.sample && <span className="text-xs text-ink-faint">sample data</span>}
    </span>
  );
}

/** The whole machine's own status pill and score (brief 70), shown next to its parts table. */
export function MachineRiskCard({ machine, risk, error, loading, refreshing, onRefresh }: {
  machine: Machine;
  risk: OwnRisk | null;
  error: unknown;
  loading: boolean;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const own = hasOwnScore(machine);
  const eq = risk?.equipment ?? null;
  return (
    <Card>
      <CardHeader title="Whole machine" subtitle="Risk of the machine as one unit, next to its parts."
        actions={own && !risk?.sample ? (
          <Button size="sm" variant="secondary" disabled={refreshing || loading} onClick={onRefresh}>
            {refreshing ? "Refreshing…" : "Refresh risk"}
          </Button>
        ) : undefined} />
      <div className="space-y-3 px-4 py-3 text-sm">
        {error != null ? <ErrorNotice error={error} />
          : loading ? <div role="status" className="space-y-2"><span className="sr-only">Loading machine risk</span><Skeleton className="h-5 w-40" /><Skeleton className="h-4 w-56" /></div>
          : !own ? (
            <p className="text-ink-muted">
              Scored through its devices. Set this machine&apos;s model to score it as a whole as well.
            </p>
          ) : !eq ? (
            <p className="text-ink-muted">Not scored yet. Refresh risk to score this machine from its model, key spare parts and work orders.</p>
          ) : <MachineRiskBody eq={eq} sample={!!risk?.sample} computedAt={risk?.computedAt ?? null} />}
      </div>
    </Card>
  );
}

function MachineRiskBody({ eq, sample, computedAt }: { eq: EquipmentRisk; sample: boolean; computedAt: string | null }) {
  const model = [eq.oem, eq.model].filter(Boolean).join(" ");
  const factors = eq.factors.filter((f) => f.points !== 0);
  const parts = eq.key_parts ?? [];
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={ownLifecycle(eq)} />
        <BandBadge band={eq.band} score={eq.score} />
        <span className="text-xs text-ink-muted">risk</span>
      </div>
      <p className="text-xs text-ink-muted">
        {model ? <>Model <span className="text-ink">{model}</span></> : "Model not set"}
        {" · "}
        {eq.lifecycle_source_url
          ? <a className="underline underline-offset-2 hover:text-ink" href={eq.lifecycle_source_url} target="_blank" rel="noreferrer">lifecycle source</a>
          : sample ? "sample lifecycle" : "no lifecycle record yet"}
      </p>
      {factors.length > 0 && (
        <NamedTable className="w-full text-xs">
          <caption className="sr-only">Score factors</caption>
          <tbody>
            {factors.map((f) => (
              <tr key={f.name} className="border-t border-line align-top">
                <th scope="row" className="py-1.5 pr-2 text-left font-medium text-ink">{FACTOR_LABEL[f.name] ?? f.name}</th>
                <td className="py-1.5 pr-2 font-mono tabular-nums text-ink">{f.points > 0 ? "+" : ""}{f.points}</td>
                <td className="py-1.5 text-ink-muted">{f.reason}</td>
              </tr>
            ))}
          </tbody>
        </NamedTable>
      )}
      {parts.length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold text-ink-muted">Key spare parts</h3>
          <ul className="divide-y divide-line rounded-md border border-line">
            {parts.map((p) => (
              <li key={p.catalog_part_id} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2">
                <PartChip catalog={p.catalog_number} />
                {p.description && <span className="text-xs text-ink-muted">{p.description}</span>}
                <span className="ml-auto flex items-center gap-2">
                  <StatusPill status={p.lifecycle_status} />
                  <span className="text-xs tabular-nums text-ink-muted">{p.qty_on_shelf} on shelf</span>
                </span>
                <div className="basis-full empty:hidden"><SparetechFacts catalogNumber={p.catalog_number} /></div>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="flex flex-wrap items-center gap-2 text-xs text-ink-faint">
        <span>Rule verdict · weights {eq.weights_version}. A planning signal, not an install decision.</span>
        {sample ? <Badge tone="info">Sample data</Badge> : computedAt ? <span>Refreshed {fmtTime(computedAt)}</span> : null}
      </p>
    </>
  );
}
