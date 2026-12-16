"use client";
/**
 * The line picker (brief 104 addendum, "line first"): the Lines item opens here. Cards per line (plant, owner, OEE
 * today, open incidents): "My lines" first, then "All lines in <plant>". Users with one line skip it (`?all=1`
 * shows it anyway). Once a line is chosen everything else happens inside it.
 */
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { MetricValue } from "@/components/metric/metric-value";
import { fromRatio } from "@/features/metric-source/format";
import { loadScorecard } from "@/features/home/load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listMembers } from "@/features/tenants/api";
import { memberLabel } from "@/features/tenants/logic";
import { useTenant } from "@/features/tenants/tenant-provider";
import { loadAllLines } from "./all-lines";
import { listLinePeople } from "./api";
import { needsLinePick, pickerGroups, pickerSkip, type PickerLine } from "./logic";
import { usePersona } from "./persona-provider";

const enc = encodeURIComponent;
type Card = PickerLine & { owners: string[]; oee: number | null; incidents: number | null };

export function LinePicker() {
  const { profile } = usePersona();
  const { active } = useTenant();
  const router = useRouter();
  const showAll = useSearchParams()?.get("all") === "1";
  const data = useLoad(async (): Promise<Card[]> => {
    const soft = <T,>(p: Promise<T>) => p.catch(() => null);
    const [lines, cards, members] = await Promise.all([
      loadAllLines(), soft(loadScorecard()), active ? soft(listMembers(active.id)) : Promise.resolve(null),
    ]);
    const name = (id: string) => { const m = members?.find((x) => x.user_id === id); return m ? memberLabel(m).primary : null; };
    const people = await Promise.all(lines.slice(0, 60).map((l) => soft(listLinePeople(l.id))));
    return lines.map((l, i) => {
      const c = cards?.find((x) => x.lineId === l.id);
      const owners = (people[i] ?? []).filter((p) => p.role === "owner").map((p) => name(p.user_id)).filter((n): n is string => !!n);
      return { ...l, owners, oee: c?.hasData ? c.oeeToday : null, incidents: c ? c.openIncidents : null };
    });
  }, [active?.id]);

  const mine = profile?.lines ?? [];
  const skip = data.data && profile && !showAll ? pickerSkip(data.data.map((l) => l.id), mine) : null;
  useEffect(() => { if (skip) router.replace(`/lines/${enc(skip)}`); }, [skip, router]);

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title="Choose a line" description="Everything happens inside a line: its machines, losses, shift, plans and engineering."
        actions={<><ButtonLink href="/settings/lines">My lines</ButtonLink><ButtonLink href="/plants">Plants</ButtonLink></>} />
      {needsLinePick(profile) && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent bg-accent-soft px-4 py-3">
          <p className="text-sm text-ink"><span className="font-semibold">Which lines are yours?</span> Pick the lines you own so the app opens on them.</p>
          <ButtonLink href="/settings/lines" variant="primary">Pick my lines</ButtonLink>
        </div>
      )}
      {data.error != null ? <ErrorNotice error={data.error} />
        : !data.data || skip ? <SkeletonRows rows={4} label="Loading lines" />
        : data.data.length === 0 ? (
          <EmptyState title="No lines yet" body="Lines belong to a plant. Add a plant and its lines, or import your asset register."
            action={<ButtonLink href="/add-data" variant="primary">Add data</ButtonLink>} />
        ) : (
          <div className="space-y-6">
            {pickerGroups(data.data, mine).map((g) => (
              <section key={g.key} aria-labelledby={`grp-${g.key}`}>
                <h2 id={`grp-${g.key}`} className="mb-2 text-sm font-semibold text-ink">{g.title}</h2>
                <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {g.lines.map((l) => {
                    const mineRow = mine.find((x) => x.line_id === l.id);
                    return (
                      <li key={l.id}>
                        <Link href={`/lines/${enc(l.id)}`} data-line-choice={l.id}
                          className="block rounded-lg border border-line bg-surface px-4 py-3 shadow-card hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                          <span className="flex items-start justify-between gap-2">
                            <span className="min-w-0">
                              <span className="block truncate text-sm font-semibold text-ink">{l.name}</span>
                              <span className="block truncate text-xs text-ink-muted">{l.plant}</span>
                            </span>
                            {mineRow && <Badge tone={mineRow.role === "owner" ? "accent" : "neutral"}>{mineRow.role === "owner" ? (mineRow.confirmed === false ? "Yours · unconfirmed" : "Yours") : "You work on it"}</Badge>}
                          </span>
                          <span className="mt-3 grid grid-cols-3 gap-2 text-xs">
                            <span><span className="block text-ink-muted">Owner</span><span className="block truncate text-ink">{l.owners.join(", ") || "None yet"}</span></span>
                            <span><span className="block text-ink-muted">OEE today</span><span className="block tabular-nums text-ink"><MetricValue kpi="oee" value={fromRatio(l.oee)} period="today" /></span></span>
                            <span><span className="block text-ink-muted">Open incidents</span><span className="block tabular-nums text-ink">{l.incidents ?? "–"}</span></span>
                          </span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
          </div>
        )}
    </div>
  );
}
