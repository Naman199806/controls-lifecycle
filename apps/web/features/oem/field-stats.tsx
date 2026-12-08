"use client";
/** Field data for the OEM: anonymous aggregates only (rules.anonymise: at least 3 plants per row). */
import { useState } from "react";
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Select, Skeleton, Table, Td, Th } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { getFieldStats, listProducts, refreshFieldStats } from "./api";
import { CATEGORY_LABEL, K_MIN_PLANTS, STAT_LABEL, groupStats, statValue } from "./logic";
import type { FieldStat, Membership, RefreshResult } from "./types";
import { useLoad } from "./use-load";

function keyCell(s: FieldStat) {
  if (s.kind === "mtbf") return <span className="text-ink-muted">All stops</span>;
  if (s.kind === "common_fix") return <span><span className="font-mono">{s.key}</span> <span className="text-ink-muted">→</span> {CATEGORY_LABEL[s.category ?? ""] ?? s.category}</span>;
  return <span className="font-mono">{s.key}</span>;
}

export function FieldStatsView({ m, canWrite }: { m: Membership; canWrite: boolean }) {
  const orgId = m.org.id;
  const [productId, setProductId] = useState("");
  const products = useLoad(() => listProducts(orgId), [orgId]);
  const stats = useLoad(() => getFieldStats(orgId, productId || undefined), [orgId, productId]);
  const [refreshing, setRefreshing] = useState(false);
  const [result, setResult] = useState<RefreshResult | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function refresh() {
    setRefreshing(true);
    setError(null);
    try {
      setResult(await refreshFieldStats(orgId));
      stats.reload();
    } catch (e) {
      setError(e);
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <div className="space-y-4">
      <PageHeader eyebrow={m.org.name} title="Field data"
        description={`How your models behave at the plants that chose to share. Every row is an aggregate over at least ${K_MIN_PLANTS} plants; you never see which plants.`}
        actions={
          <>
            <label className="sr-only" htmlFor="oem-stat-model">Model</label>
            <Select id="oem-stat-model" value={productId} onChange={(e) => setProductId(e.target.value)} className="w-40">
              <option value="">All models</option>
              {products.data?.map((p) => <option key={p.id} value={p.id}>{p.model}</option>)}
            </Select>
            {canWrite && <Button onClick={refresh} disabled={refreshing}>{refreshing ? "Recomputing…" : "Recompute"}</Button>}
          </>
        } />

      {result && (
        <p role="status" className="rounded-md border border-info/30 bg-info-soft px-3 py-2 text-sm">
          {result.enough_plants
            ? `Recomputed over the last ${result.window_days} days: ${result.written} rows shown, ${result.suppressed} held back because fewer than ${result.k} plants reported them.`
            : `Fewer than ${result.k} plants share data on any of your models yet, so there is nothing to show.`}
        </p>
      )}
      {error != null && <ErrorNotice error={error} />}

      {stats.error ? <ErrorNotice error={stats.error} /> : !stats.data ? (
        <div className="grid gap-4 md:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-40" />)}</div>
      ) : stats.data.items.length === 0 ? (
        <EmptyState title="No field data yet"
          body={`Plants opt in per OEM from their settings. Once at least ${K_MIN_PLANTS} plants running one of your models share, recompute to see top fault codes, part intervals, MTBF and common fixes.`} />
      ) : (
        groupStats(stats.data.items).map((g) => (
          <section key={g.model} aria-labelledby={`model-${g.model}`} className="space-y-3">
            <h2 id={`model-${g.model}`} className="font-mono text-sm font-semibold text-ink">{g.model}</h2>
            <div className="grid gap-4 md:grid-cols-2">
              {g.kinds.map(({ kind, rows }) => (
                <Card key={kind}>
                  <CardHeader title={STAT_LABEL[kind]} subtitle={kind === "common_fix" ? "Approved root-cause category per fault code" : undefined} />
                  <Table>
                    <thead><tr><Th>{kind === "part_interval" ? "Part" : kind === "mtbf" ? "" : "Fault code"}</Th><Th className="text-right">Value</Th><Th className="text-right">Plants</Th></tr></thead>
                    <tbody>
                      {rows.map((s) => (
                        <tr key={`${s.key}-${s.category ?? ""}`}>
                          <Td>{keyCell(s)}</Td>
                          <Td className="text-right tabular-nums">{statValue(s)}</Td>
                          <Td className="text-right tabular-nums"><Badge>{s.plant_count}</Badge></Td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </Card>
              ))}
            </div>
          </section>
        ))
      )}

      {stats.data && (
        <p className="text-xs text-ink-faint">
          Rule: {stats.data.source}
          {stats.data.computed_at && <> Last computed {new Date(stats.data.computed_at).toLocaleString("en-GB", { timeZone: "UTC" })} UTC.</>}
        </p>
      )}
    </div>
  );
}
