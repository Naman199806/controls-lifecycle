"use client";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, ButtonLink, Card, CardHeader, EmptyState, Field, PageHeader, Select, Skeleton, Stat,
  StatusPill, cx,
} from "@/components/ui/primitives";
import { PasteButton } from "@/features/bulk/bulk-bars";
import { useLoad } from "@/features/plants/use-load";
import { availability } from "@/features/parts/api";
import { catalogKey } from "@/features/parts/logic";
import { PartAvailability } from "@/features/parts/part-availability";
import { getRecommendations, listSparePlants } from "./api";
import {
  DEFAULT_FILTERS, LIFECYCLE_FILTERS, PRIORITY_FILTERS, PRIORITY_LABEL, PRIORITY_TONE, applyFilters, countSpares,
  criticalityText, csvFilename, isFiltered, migrationHref, sourceParts, splitReason,
} from "./logic";
import { scenarioFrom } from "./mock";
import type { LifecycleFilter, SpareFilters, SpareRecommendation, SparesRecommendations } from "./types";
import { PartChip } from "@/components/parts/part-chip";
import { SparetechFacts } from "@/features/partners/sparetech-facts";

/** /spares: which spares to buy first for a plant, how many, and why. Quantities are a rule verdict. */
export function SparesView({ mock, plant: plantParam }: { mock?: string | null; plant?: string | null }) {
  const scenario = scenarioFrom(mock);
  const plants = useLoad(() => listSparePlants(scenario), [scenario]);
  const [picked, setPicked] = useState<string | null>(plantParam ?? null);
  const plantId = picked ?? plants.data?.[0]?.id ?? null;
  const recs = useLoad(
    () => (plantId ? getRecommendations(plantId, scenario) : new Promise<SparesRecommendations>(() => {})),
    [plantId, scenario],
  );
  // ?catalog= (from "See spares" on any part): filter to it and open its row.
  const catalogParam = useSearchParams().get("catalog")?.trim().slice(0, 100) || null;
  const [filters, setFilters] = useState<SpareFilters>(() => (catalogParam ? { ...DEFAULT_FILTERS, query: catalogParam } : DEFAULT_FILTERS));
  const [open, setOpen] = useState<Set<string>>(new Set());

  // Data for another plant is still on screen until the new load lands: treat it as loading.
  const data = recs.data && recs.data.plant_id === plantId ? recs.data : null;
  const shown = data ? applyFilters(data.items, { ...filters, query: "" }) : null;
  const seeded = data ? applyFilters(data.items, { ...filters, query: catalogParam ?? "" }) : null;
  const counts = data ? countSpares(data.items) : null;
  const error = plants.error ?? recs.error;

  // One availability call for every row on screen; opening a row then reads the page cache.
  const shownKey = (shown ?? []).map((r) => r.catalog_number).join("|");
  useEffect(() => {
    if (!shown || !plantId) return;
    for (const r of shown.slice(0, 200)) availability.load(r.catalog_number, plantId).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownKey, plantId]);
  // The ?catalog= row starts open until the user closes it.
  // Exact part (base and series) first; a link without a series opens the row when it is the only one left.
  const autoOpen = !catalogParam || !seeded ? null
    : seeded.find((r) => catalogKey(r.catalog_number) === catalogKey(catalogParam))?.catalog_number
      ?? (seeded.length === 1 ? seeded[0].catalog_number : null);
  const [autoClosed, setAutoClosed] = useState(false);
  const isOpen = (cat: string) => open.has(cat) || (cat === autoOpen && !autoClosed);
  const noPlants = plants.data?.length === 0;
  const expandedIds = useMemo(() => new Set((shown ?? []).filter((r) => isOpen(r.catalog_number)).map((r) => r.catalog_number)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [shown, open, autoOpen, autoClosed]);
  const toggleButton = (r: SpareRecommendation) => {
    const rowOpen = isOpen(r.catalog_number);
    return (
      <Button size="sm" variant="ghost" aria-expanded={rowOpen} onClick={() => toggle(r.catalog_number)}>
        {rowOpen ? "Hide details" : `Where and why (${r.reasons.length})`}
      </Button>
    );
  };
  const columns = useMemo<Column<SpareRecommendation>[]>(() => [
    { id: "priority", header: "Priority", value: (r) => PRIORITY_LABEL[r.priority], sortValue: (r) => r.priority_points, cell: (r) => <PriorityBadge r={r} />, phone: 2, filter: "select" },
    { id: "part", header: "Part", value: (r) => r.catalog_number, pinned: true, phone: 1, className: "min-w-[220px]",
      searchText: (r) => `${r.description ?? ""} ${r.vendor}`,
      cell: (r) => (<><PartChip catalog={r.catalog_number} noReserve /><div className="text-xs text-ink-muted">{r.description ?? "No description"} · {r.vendor || "Vendor not given"}</div></>) },
    { id: "lifecycle", header: "Lifecycle", value: (r) => r.lifecycle_status, cell: (r) => <StatusPill status={r.lifecycle_status} />, filter: "select" },
    { id: "installed", header: "Installed", unit: "units", numeric: true, value: (r) => r.installed_qty },
    { id: "shelf", header: "On the shelf", unit: "units", numeric: true, value: (r) => r.on_shelf,
      cell: (r) => (<>{r.on_shelf}{r.mismatch_on_shelf > 0 && <div className="text-xs text-ink-faint">+{r.mismatch_on_shelf} other series</div>}</>) },
    { id: "target", header: "Target", unit: "units", numeric: true, value: (r) => r.target_qty },
    { id: "shortfall", header: "Shortfall", unit: "units", numeric: true, value: (r) => r.shortfall, phone: 3,
      cell: (r) => <span className={cx("font-semibold", r.shortfall ? "text-ink" : "text-ink-faint")}>{r.shortfall}</span> },
    { id: "last_time_buy", header: "Last-time-buy", date: true, value: (r) => r.last_time_buy, defaultHidden: true },
    { id: "action", header: "Action", value: (r) => r.action, className: "min-w-[180px]", cell: (r) => <ActionText r={r} /> },
    { id: "why", header: "Reasons", sortable: false, noExport: true, value: (r) => r.reasons.length, cell: (r) => <div className="text-right">{toggleButton(r)}</div> },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [open, autoOpen, autoClosed]);

  function toggle(cat: string) {
    if (cat === autoOpen && !autoClosed && !open.has(cat)) { setAutoClosed(true); return; }
    setOpen((cur) => {
      const next = new Set(cur);
      if (next.has(cat)) next.delete(cat); else next.add(cat);
      return next;
    });
  }

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader
        title="Spares to buy"
        description="Which spares to buy first for a plant, how many, and why. Targets come from how many are installed, machine criticality, lifecycle status and failure history; only exact catalog number and series matches count as on the shelf."
        actions={<>
          {plantId && <PasteButton target="spares" scopeId={plantId} onDone={() => recs.reload()} label="Paste stock from Excel" />}
          <div className="w-full sm:w-64">
            <label htmlFor="spares-plant" className="sr-only">Plant</label>
            <Select id="spares-plant" value={plantId ?? ""} disabled={!plants.data}
              onChange={(e) => { setPicked(e.target.value); setOpen(new Set()); }}>
              {!plants.data && <option value="">Loading plants…</option>}
              {plants.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </div>
        </>}
      />

      {data && (
        <p className="mb-4 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
          <Badge tone="neutral">Rule verdict</Badge>
          <span>Spares policy <span className="font-mono">{data.policy_version}</span> · as of <span className="tabular-nums">{data.as_of}</span>.</span>
          <span>{data.note}</span>
        </p>
      )}

      {error == null && !noPlants && <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-5">
        {counts && data ? <>
          <Stat label="Parts to buy" value={counts.toBuy} hint={`of ${data.totals.lines} installed parts`} />
          <Stat label="Units short" value={counts.unitsShort} tone={counts.unitsShort ? "accent" : undefined}
            hint={`${data.totals.on_shelf} on the shelf, target ${data.totals.target}`} />
          <Stat label="Critical" value={counts.critical} tone={counts.critical ? "danger" : undefined} hint="Buy these first" />
          <Stat label="Discontinued" value={counts.discontinued} tone={counts.discontinued ? "danger" : undefined} hint="Buy remaining stock or plan migration" />
          <Stat label="End of life" value={counts.endOfLife} hint="Watch the last-time-buy date" />
        </> : [0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-[86px]" />)}
      </div>}

      <Card aria-labelledby="spares-list-title">
        <CardHeader
          title={<span id="spares-list-title">Recommendations</span>}
          subtitle="Most urgent first. Open a row to see every reason and its source."
        />
        <div className="flex flex-col gap-3 border-b border-line px-4 py-3">
          <div role="tablist" aria-label="Filter by priority" className="-mx-1 flex gap-1 overflow-x-auto">
            {PRIORITY_FILTERS.map((f) => {
              const n = f.value === "all" ? data?.items.length
                : f.value === "short" ? counts?.toBuy : data?.totals.by_priority[f.value];
              return (
                <button key={f.value} role="tab" type="button" aria-selected={filters.priority === f.value}
                  onClick={() => setFilters((cur) => ({ ...cur, priority: f.value }))}
                  className={cx("h-10 shrink-0 rounded-md px-3 text-sm md:h-8",
                    filters.priority === f.value ? "bg-accent-soft font-medium text-accent-strong" : "text-ink-muted hover:bg-surface-sunken hover:text-ink")}>
                  {f.label}{n != null && <span className="ml-1.5 tabular-nums text-ink-faint">{n}</span>}
                </button>
              );
            })}
          </div>
          <div className="sm:max-w-[260px]">
            <Field label="Lifecycle">
              <Select value={filters.lifecycle}
                onChange={(e) => setFilters((cur) => ({ ...cur, lifecycle: e.target.value as LifecycleFilter }))}>
                {LIFECYCLE_FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
              </Select>
            </Field>
          </div>
        </div>

        <div className="px-4 py-3">
          {error != null ? (
            <ErrorNotice error={error} />
          ) : noPlants ? (
            <EmptyState
              title="No plants yet"
              body="Spares recommendations are worked out per plant. Create a plant and add its machines first."
              action={<ButtonLink href="/plants" variant="primary">Add a plant</ButtonLink>}
            />
          ) : shown === null || !data ? (
            <div className="space-y-2" aria-busy="true" aria-label="Loading recommendations">
              {[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-12" />)}
            </div>
          ) : data.items.length === 0 ? (
            <EmptyState
              title="No installed parts in this plant yet"
              body="Recommendations appear once the plant has machines with devices. Add a machine and upload its PLC file, then import the storeroom so the shelf count is known."
              action={<ButtonLink href="/plants" variant="primary">Add machines</ButtonLink>}
            />
          ) : shown.length === 0 ? (
            <EmptyState
              title="Nothing matches these filters"
              body={isFiltered(filters) ? "Try another priority or lifecycle status, or clear the search." : undefined}
              action={<Button onClick={() => setFilters(DEFAULT_FILTERS)}>Clear filters</Button>}
            />
          ) : (
            <DataTable<SpareRecommendation> tableId="spares" label="Spares recommendations" noun={{ one: "part", many: "parts" }}
              columns={columns} rows={shown} rowId={(r) => r.catalog_number} initialQuery={catalogParam ?? undefined}
              csvName={data ? csvFilename(data.plant_name, data.as_of).replace(/\.csv$/, "") : "spares"}
              expandedIds={expandedIds} maxHeightClass="max-h-[75vh]"
              cardFooter={(r) => <div className="mt-1 flex justify-end">{toggleButton(r)}</div>}
              renderExpanded={(r) => (<>
                {plantId && <PartAvailability catalogNumber={r.catalog_number} plantId={plantId} from="spares" hide={["spares"]} />}
                <Reasons r={r} />
                <SparetechFacts catalogNumber={r.catalog_number} />
              </>)} />
          )}
        </div>
      </Card>
    </div>
  );
}

function PriorityBadge({ r }: { r: SpareRecommendation }) {
  return <Badge tone={PRIORITY_TONE[r.priority]}>{PRIORITY_LABEL[r.priority]}</Badge>;
}

function ActionText({ r }: { r: SpareRecommendation }) {
  const href = migrationHref(r);
  return (
    <span className="inline-flex flex-col gap-0.5">
      <span className={r.shortfall ? "text-ink" : "text-ink-muted"}>{r.action}</span>
      {href && <a href={href} className="text-xs text-accent-strong underline underline-offset-2 hover:text-ink">Open migration plan</a>}
    </span>
  );
}

function Reasons({ r }: { r: SpareRecommendation }) {
  return (
    <div className="text-sm">
      <p className="mb-1.5 text-xs text-ink-muted">
        <span className="font-medium text-ink">Rule verdict</span> · priority {r.priority_points} points ·
        machine criticality {criticalityText(r.max_criticality)} · {r.failures} failure{r.failures === 1 ? "" : "s"} in the window
        {r.last_time_buy && <> · last-time-buy <span className="tabular-nums">{r.last_time_buy}</span></>}
      </p>
      <ul className="list-disc space-y-1 pl-5">
        {r.reasons.map((reason) => {
          const { text, source } = splitReason(reason);
          return (
            <li key={reason} className="text-ink">
              {text}
              {source && (
                <span className="text-xs text-ink-muted"> · Source:{" "}
                  {sourceParts(source).map((p, i) => p.url
                    ? <a key={i} href={p.text} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">{p.text}<span className="sr-only"> (opens in a new tab)</span></a>
                    : <span key={i}>{p.text}</span>)}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
