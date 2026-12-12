"use client";
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, ButtonLink, Card, CardHeader, PageHeader, Skeleton, Stat, StatusPill,
} from "@/components/ui/primitives";
import { CategoryLabel } from "@/features/plants/category-icon";
import { categoryLabel, toCategory } from "@/features/plants/equipment";
import { useLoad } from "@/features/plants/use-load";
import { useTenant } from "@/features/tenants/tenant-provider";
import { TakeTourButton } from "@/features/tour";
import { KpiTiles } from "./kpi-tiles";
import { MorningTiles } from "./morning-tiles";
import { TopOpportunityTile } from "@/features/proposals/top-opportunity-tile";
import { loadDashboard, type DashboardData } from "./load-dashboard";
import type { DeviceRow } from "./summarize";
import { PartChip } from "@/components/parts/part-chip";

export function DashboardView() {
  const { active } = useTenant();
  const { data, error, reload } = useLoad(loadDashboard, [active?.id ?? null]);

  return (
    <div>
      <PageHeader
        eyebrow={active?.name}
        title="Overview"
        description="Your morning view: what is down now, the biggest loss, the best fix, and the parts at risk."
        actions={data?.sample ? <><Badge tone="info">Sample data</Badge><TakeTourButton className="min-h-11 md:min-h-0" /></> : undefined}
      />
      {error ? <DashboardError error={error} onRetry={reload} />
        : !data ? <DashboardSkeleton />
        : data.summary.devices === 0 && data.summary.machinesScored === 0 ? <FirstRunCard pendingReview={data.pendingReview} />
        : <DashboardBody data={data} tenantKey={active?.id ?? null} />}
    </div>
  );
}

function DashboardBody({ data, tenantKey }: { data: DashboardData; tenantKey: string | null }) {
  const s = data.summary;
  const lc = (n: number) => (data.lifecycleKnown ? n : "—");
  const lcHint = data.lifecycleKnown ? undefined : "Lifecycle data not available yet";
  const eol = s.endOfLife + s.machineEndOfLife;
  const disc = s.discontinued + s.machineDiscontinued;
  const split = (machines: number, parts: number) => `${plural(machines, "machine")} · ${plural(parts, "part")}`;
  return (
    <div className="space-y-4">
      <MorningTiles tenantKey={tenantKey} noSpare={s.noSpare} />
      <KpiTiles tenantKey={tenantKey} />
      <TopOpportunityTile tenantKey={tenantKey} />

      <div data-tour="risk-tiles" className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        <Stat label="Machines" value={s.machines}
          hint={`${s.machinesScored} scored as a whole · ${plural(data.plants, "plant")}${data.truncated ? " (first 40 read)" : ""}`} />
        <Stat label="Parts tracked" value={s.devices} hint="Modules, drives and devices in machines" />
        <Stat label="End of Life" value={lc(eol)} tone={eol && data.lifecycleKnown ? "accent" : undefined}
          hint={lcHint ?? split(s.machineEndOfLife, s.endOfLife)} />
        <Stat label="Discontinued" value={lc(disc)} tone={disc && data.lifecycleKnown ? "danger" : undefined}
          hint={lcHint ?? split(s.machineDiscontinued, s.discontinued)} />
      </div>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Card>
          <CardHeader title="Top risks" subtitle="Machines and parts, highest rule-based risk score first"
            actions={<ButtonLink className="min-h-11 md:min-h-0" href="/installed-base" size="sm" variant="ghost">View all</ButtonLink>} />
          <ol className="divide-y divide-line">
            {s.top.map((r, i) => <RiskRow key={`${r.kind ?? "part"}/${r.machineId}/${r.name}`} rank={i + 1} row={r} />)}
          </ol>
          <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">
            Rule verdict: deterministic risk score from lifecycle, spares, failure history, criticality and downtime cost.
            A machine is scored as a whole from its model&apos;s lifecycle and its key spare parts.
            {data.sample && " Lifecycle statuses here are sample data, not vendor records."}
          </p>
        </Card>

        <div className="space-y-4">
          <ReviewCard pending={data.pendingReview} more={data.pendingMore} />
          <Card>
            <CardHeader title="Plants" />
            <div className="flex items-center justify-between gap-3 px-4 py-3">
              <p className="text-sm text-ink-muted">
                <span className="font-semibold text-ink tabular-nums">{data.plants}</span> plant{data.plants === 1 ? "" : "s"},{" "}
                <span className="font-semibold text-ink tabular-nums">{s.machines}</span> machine{s.machines === 1 ? "" : "s"}
              </p>
              <ButtonLink className="min-h-11 md:min-h-0" href="/plants" size="sm">Open</ButtonLink>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function KindBadge({ row }: { row: DeviceRow }) {
  return row.kind === "machine" ? <Badge tone="info">Machine</Badge> : <Badge>Part</Badge>;
}

function RiskRow({ rank, row }: { rank: number; row: DeviceRow }) {
  if (row.kind === "machine") return <MachineRiskRow rank={rank} row={row} />;
  const href = `/devices/${encodeURIComponent(row.name)}`;
  return (
    <li data-tour={rank === 1 ? "top-risk" : undefined} className="relative flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 hover:bg-surface-sunken/60 md:flex-nowrap">
      <span aria-hidden className="w-4 shrink-0 text-xs font-medium text-ink-faint tabular-nums">{rank}</span>
      <div className="min-w-0 flex-1 basis-40">
        <div className="flex flex-wrap items-center gap-2">
          <KindBadge row={row} />
          <Link href={href} className="font-medium text-ink after:absolute after:inset-0 hover:underline">{row.name}</Link>
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-ink-muted">
          <PartChip catalog={row.catalogNumber} noReserve />
          {row.vendor && <span>· {row.vendor}</span>}
        </div>
        <Link href={`/machines/${encodeURIComponent(row.machineId)}`}
          className="relative z-10 mt-0.5 block truncate text-xs text-ink-muted hover:text-ink hover:underline md:hidden">Machine: {row.machineName}</Link>
      </div>
      <div className="flex w-full flex-wrap items-center gap-2 pl-8 md:w-auto md:flex-nowrap md:pl-0">
        <StatusPill status={row.lifecycle} />
        {row.spare === "no_spare" && <Badge tone="danger">No spare</Badge>}
        {row.spare === "series_mismatch" && <Badge tone="accent">Spare: other series</Badge>}
        <span className="ml-auto text-right md:hidden">
          <RiskScore score={row.score} />
        </span>
      </div>
      <Link href={`/machines/${encodeURIComponent(row.machineId)}`}
        className="relative z-10 hidden w-36 truncate text-sm text-ink-muted hover:text-ink hover:underline md:block">{row.machineName}</Link>
      <span className="hidden w-14 shrink-0 text-right md:block"><RiskScore score={row.score} /></span>
    </li>
  );
}

/** A whole machine (compressor, robot, CNC...) scored as one unit. Links to its machine page. */
function MachineRiskRow({ rank, row }: { rank: number; row: DeviceRow }) {
  const href = `/machines/${encodeURIComponent(row.machineId)}`;
  const model = [row.vendor, row.catalogNumber].filter(Boolean).join(" ");
  const cat = toCategory(row.category);
  return (
    <li data-tour={rank === 1 ? "top-risk" : undefined} className="relative flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 hover:bg-surface-sunken/60 md:flex-nowrap">
      <span aria-hidden className="w-4 shrink-0 text-xs font-medium text-ink-faint tabular-nums">{rank}</span>
      <div className="min-w-0 flex-1 basis-40">
        <div className="flex flex-wrap items-center gap-2">
          <KindBadge row={row} />
          <Link href={href} className="font-medium text-ink after:absolute after:inset-0 hover:underline">{row.name}</Link>
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-ink-muted">
          {model ? <span>{model}</span> : <span>Model not set</span>}
        </div>
      </div>
      <div className="flex w-full flex-wrap items-center gap-2 pl-8 md:w-auto md:flex-nowrap md:pl-0">
        <StatusPill status={row.lifecycle} />
        <span className="ml-auto text-right md:hidden">
          <RiskScore score={row.score} />
        </span>
      </div>
      <span className="hidden w-36 overflow-hidden md:block" title={cat ? categoryLabel(cat) : undefined}>
        <CategoryLabel category={cat} className="max-w-full [&>span:last-child]:truncate" />
      </span>
      <span className="hidden w-14 shrink-0 text-right md:block"><RiskScore score={row.score} /></span>
    </li>
  );
}

function RiskScore({ score }: { score: number | null }) {
  if (score == null) return <span className="text-xs text-ink-faint">Not scored</span>;
  return (
    <span className="inline-flex flex-col items-end leading-tight">
      <span className="text-base font-semibold text-ink tabular-nums">{score}</span>
      <span className="text-xs text-ink-faint">risk</span>
    </span>
  );
}

function ReviewCard({ pending, more }: { pending: number | null; more: boolean }) {
  return (
    <Card>
      <CardHeader title="Review queue" subtitle="AI suggestions waiting for a person to confirm" />
      <div className="flex items-center justify-between gap-3 px-4 py-3">
        {pending == null
          ? <p className="text-sm text-ink-muted">Not available for this sign-in.</p>
          : <p className="text-sm text-ink-muted"><span className="text-2xl font-semibold text-ink tabular-nums">{pending}{more ? "+" : ""}</span> pending</p>}
        {pending != null && pending > 0 && <ButtonLink className="min-h-11 md:min-h-0" href="/review" variant="primary" size="sm">Review now</ButtonLink>}
      </div>
    </Card>
  );
}

/** Shown when the tenant has no devices yet. Exported for the /design gallery. */
export function FirstRunCard({ pendingReview = null }: { pendingReview?: number | null }) {
  return (
    <div className="space-y-4">
      <Card className="px-5 py-6 md:px-8 md:py-8">
        <p className="text-xs font-medium uppercase tracking-wide text-accent-strong">Get started</p>
        <h2 className="mt-1 text-lg font-semibold text-ink">Add your first devices</h2>
        <p className="mt-1 max-w-xl text-sm text-ink-muted">
          Racklore reads controller project exports and nameplate photos to build your installed base, then shows
          which parts are End of Life, Discontinued or missing a spare. Nothing is written back to your plant systems.
        </p>
        <ol className="mt-5 grid gap-3 md:grid-cols-2">
          <li className="rounded-lg border border-line bg-surface-sunken/50 p-4">
            <p className="text-sm font-semibold text-ink">Upload a project file</p>
            <p className="mt-1 text-xs text-ink-muted">Rockwell .L5X, Siemens .AML or a CSV export.</p>
            <ButtonLink href="/upload" variant="primary" className="mt-3">Upload file</ButtonLink>
          </li>
          <li className="rounded-lg border border-line bg-surface-sunken/50 p-4">
            <p className="text-sm font-semibold text-ink">Capture a nameplate</p>
            <p className="mt-1 text-xs text-ink-muted">Photograph a module label during a walkdown.</p>
            <ButtonLink href="/capture" className="mt-3">Capture nameplate</ButtonLink>
          </li>
        </ol>
      </Card>
      {pendingReview != null && pendingReview > 0 && <ReviewCard pending={pendingReview} more={false} />}
    </div>
  );
}

export function DashboardSkeleton() {
  return (
    <div role="status" aria-live="polite" className="space-y-4">
      <span className="sr-only">Loading overview…</span>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Card key={i} className="space-y-2 px-4 py-3">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-7 w-12" />
            <Skeleton className="h-3 w-32" />
          </Card>
        ))}
      </div>
      <Card>
        <div className="border-b border-line px-4 py-3"><Skeleton className="h-4 w-24" /></div>
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className="flex items-center gap-4 border-b border-line px-4 py-3 last:border-0">
            <Skeleton className="h-4 w-4" />
            <div className="flex-1 space-y-1.5"><Skeleton className="h-4 w-40" /><Skeleton className="h-3 w-28" /></div>
            <Skeleton className="h-5 w-24 rounded-full" />
            <Skeleton className="hidden h-4 w-28 md:block" />
          </div>
        ))}
      </Card>
    </div>
  );
}

export function DashboardError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div className="space-y-3">
      <ErrorNotice error={error} />
      <Button className="min-h-11 md:min-h-0" onClick={onRetry}>Try again</Button>
    </div>
  );
}
