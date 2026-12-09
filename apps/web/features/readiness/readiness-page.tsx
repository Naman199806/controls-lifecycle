"use client";
/** Line › Readiness (brief 126): how well Racklore knows this line, the ten fixes that matter most (ranked by how
 *  many answers each unlocks), and what it can and can't answer today, per machine. Read-only: nothing is written
 *  to a PLC, MES or CMMS, and nothing here says a part is safe to install. */
import Link from "next/link";
import { Suspense } from "react";
import { useParams } from "next/navigation";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, CardHeader, EmptyState, PageHeader, Stat } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getReadiness } from "./api";
import { BAND_LABEL, band, canCount, partCount, partPercent, unlocksLabel } from "./logic";
import type { Readiness } from "./types";

const enc = encodeURIComponent;
const TONE = { low: "danger", partial: "accent", good: "success" } as const;

function ScoreCard({ r }: { r: Readiness }) {
  const b = band(r.score);
  const { can, cannot } = canCount(r);
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <Stat label="Readiness" value={`${r.score} / 100`} hint={BAND_LABEL[b]} tone={b === "low" ? "danger" : b === "partial" ? "accent" : undefined} />
      <Stat label="Can answer today" value={can} hint="across the machines on this line" />
      <Stat label="Can't answer yet" value={cannot} hint={`${r.fixes_total} fixes would close the gap`} />
    </div>
  );
}

function PartsCard({ r }: { r: Readiness }) {
  return (
    <Card aria-label="What the score is made of">
      <CardHeader title="What the score is made of" subtitle="Eight parts, each worth the points shown" />
      <ul className="divide-y divide-line">
        {r.parts.map((p) => (
          <li key={p.key} className="px-4 py-2.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="text-sm font-medium text-ink">{p.label}</span>
              <span className="text-xs tabular-nums text-ink-muted">{partCount(p)} · {p.points} of {p.weight} points</span>
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-surface-sunken" role="img"
              aria-label={`${p.label}: ${partPercent(p)} percent`}>
              <div className="h-full rounded-full bg-accent" style={{ width: `${partPercent(p)}%` }} />
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function FixesCard({ r }: { r: Readiness }) {
  return (
    <Card aria-label="Top fixes">
      <CardHeader title={r.fixes.length ? `Top ${r.fixes.length} fixes` : "Nothing to fix"}
        subtitle={r.fixes_total > r.fixes.length ? `Ranked by answers unlocked. ${r.fixes_total - r.fixes.length} more after these.` : "Ranked by answers unlocked"} />
      {r.fixes.length === 0 ? (
        <EmptyState title="Racklore has what it needs for this line" body="Every part of the score is complete." />
      ) : (
        <ol className="divide-y divide-line">
          {r.fixes.map((f) => (
            <li key={`${f.kind}-${f.machine_id ?? "line"}`} className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="text-sm text-ink"><span className="mr-2 tabular-nums text-ink-faint">{f.rank}.</span>{f.text}</p>
                <p className="mt-1 flex flex-wrap gap-1.5">
                  <Badge tone={f.unlocks > 0 ? "info" : "neutral"}>{unlocksLabel(f.unlocks)}</Badge>
                  <Badge tone="success">+{f.points} points</Badge>
                </p>
              </div>
              <ButtonLink href={f.href} size="sm">Do this</ButtonLink>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function MachinesCard({ r }: { r: Readiness }) {
  return (
    <Card aria-label="What I can answer today">
      <CardHeader title={"What I can answer today, and what I can't yet"} subtitle="Per machine, in plain words" />
      {r.machines.length === 0 ? (
        <EmptyState title="No machines on this line yet" body="Add the machines first: nothing else can be answered until they exist." />
      ) : (
        <ul className="divide-y divide-line">
          {r.machines.map((m) => (
            <li key={m.machine_id} className="px-4 py-3">
              <Link href={`/machines/${enc(m.machine_id)}`} className="text-sm font-semibold text-ink hover:underline">{m.name}</Link>
              <div className="mt-2 grid gap-3 md:grid-cols-2">
                <div>
                  <p className="text-xs font-medium text-success">I can</p>
                  {m.can.length === 0 ? <p className="mt-1 text-sm text-ink-muted">Nothing yet.</p> : (
                    <ul className="mt-1 space-y-1 text-sm text-ink">{m.can.map((c) => <li key={c.text}>{c.text}</li>)}</ul>
                  )}
                </div>
                <div>
                  <p className="text-xs font-medium text-danger">I can&apos;t yet</p>
                  {m.cannot.length === 0 ? <p className="mt-1 text-sm text-ink-muted">Nothing missing.</p> : (
                    <ul className="mt-1 space-y-1 text-sm text-ink">{m.cannot.map((c) => <li key={c.text}>{c.text}</li>)}</ul>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Inner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    const [plant, readiness] = await Promise.all([getPlant(line.plant_id), getReadiness(id)]);
    return { line, plant, readiness };
  }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading readiness" />;
  const { line, plant, readiness: r } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` }, { label: "Readiness" },
      ]} />
      <PageHeader eyebrow={line.name} title="Line readiness"
        description="How well Racklore knows this line, and the short list of fixes that makes it better. You don't need to clean everything: start at the top."
        actions={<Badge tone={TONE[band(r.score)]}>{r.score} / 100</Badge>} />
      <LineTabs lineId={line.id} />
      <div className="space-y-4">
        <ScoreCard r={r} />
        <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
          <FixesCard r={r} />
          <PartsCard r={r} />
        </div>
        <MachinesCard r={r} />
      </div>
    </div>
  );
}

export default function ReadinessPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
