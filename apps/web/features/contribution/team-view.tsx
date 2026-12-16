"use client";
/** /team/one-pagers: collect one-pagers for my team. People are listed by name or department only, never by a number. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { CONTRIBUTION_USES_API, downloadTeam, getSettings, getTeam, saveSettings } from "./api";
import { Footer, onePagerHref, PeriodSelect, recordHref } from "./bits";
import { MODE_LABEL, periodOptions } from "./logic";
import type { Mode, Scope, Sort, Team } from "./types";

export function OnePagersView() {
  const [picked, setPeriod] = useState<string | null>(null);
  const [scope, setScope] = useState<Scope>("direct");
  const [sort, setSort] = useState<Sort>("name");
  const [failed, setFailed] = useState<unknown>(null);
  const [more, setMore] = useState<{ key: string; people: Team["people"]; next: string | null } | null>(null);
  const settings = useLoad(getSettings, []);
  const mode = settings.data?.mode;
  // Today is read only once the settings have arrived: never while Next prerenders the page.
  const period = picked ?? (settings.data ? periodOptions(new Date())[0].key : "");
  const key = `${period}|${scope}|${sort}|${mode}`;
  const team = useLoad(() => (mode && mode !== "off" ? getTeam(period, scope, sort) : Promise.resolve(null)), [key]);
  if (settings.error != null) return <ErrorNotice error={settings.error} />;
  if (!settings.data) return <SkeletonRows rows={5} label="Loading one-pagers" />;
  const extra = more?.key === key ? more : null;
  const people = [...(team.data?.people ?? []), ...(extra?.people ?? [])];
  const next = extra ? extra.next : team.data?.next_cursor ?? null;

  async function run(action: () => Promise<unknown>) {
    setFailed(null);
    try { await action(); } catch (e) { setFailed(e); }
  }
  return (
    <div className="mx-auto max-w-[900px] space-y-4">
      <PageHeader eyebrow="My team" title="One-pagers"
        description="Facts about each person's work, for a quarter or a year. They see the same page you do."
        actions={<>{!CONTRIBUTION_USES_API && <Badge tone="info">Sample data</Badge>}
          {mode !== "off" && <Link href={recordHref(settings.data.me, period)} className="inline-flex min-h-11 items-center text-sm underline">My own record</Link>}</>} />
      {settings.data.is_admin && (
        <Card data-testid="module-switch">
          <CardHeader title="Who can use this" subtitle="Off until an admin turns it on. Have HR and legal review it first." />
          <div className="px-4 py-3">
            <Select aria-label="Who can use this" value={mode} className="w-auto" onChange={(e) => run(async () => { await saveSettings(e.target.value as Mode); settings.reload(); })}>
              {Object.entries(MODE_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
          </div>
        </Card>
      )}
      {failed != null && <ErrorNotice error={failed} />}
      {mode === "off" ? (
        <p className="rounded-lg border border-line bg-surface p-4 text-sm text-ink">The contribution record is turned off for this company.</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <PeriodSelect value={period} onChange={setPeriod} />
            <label className="flex items-center gap-2 text-sm text-ink">People
              <Select aria-label="People" value={scope} className="w-auto" onChange={(e) => setScope(e.target.value as Scope)}>
                <option value="direct">Direct reports</option>
                {mode === "chain" && <option value="all">Everyone under me</option>}
              </Select>
            </label>
            <label className="flex items-center gap-2 text-sm text-ink">Order
              <Select aria-label="Order" value={sort} className="w-auto" onChange={(e) => setSort(e.target.value as Sort)}>
                <option value="name">Name</option><option value="department">Department</option>
              </Select>
            </label>
            {CONTRIBUTION_USES_API && people.length > 0 && <>
              <Button onClick={() => run(() => downloadTeam(period, scope, sort, "pdf"))}>Download one PDF</Button>
              <Button onClick={() => run(() => downloadTeam(period, scope, sort, "zip"))}>Download a set (zip)</Button>
            </>}
          </div>
          {team.error != null ? <ErrorNotice error={team.error} /> : !team.data ? <SkeletonRows rows={4} label="Loading your team" /> : people.length === 0
            ? <EmptyState title="Nobody reports to you" body="There is nothing to collect. Your own record is linked above." />
            : (
              <Card>
                <ul className="divide-y divide-line">
                  {people.map((p) => (
                    <li key={p.id} data-testid="one-pager-row" className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
                      <span><span className="font-medium text-ink">{p.name}</span> <span className="text-ink-muted">{[p.title, p.department].filter(Boolean).join(" · ")}</span></span>
                      <span className="flex gap-4">
                        <Link href={onePagerHref(p.id, period)} className="inline-flex min-h-11 items-center underline md:min-h-0">One-pager</Link>
                        <Link href={recordHref(p.id, period)} className="inline-flex min-h-11 items-center underline md:min-h-0">Record</Link>
                      </span>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          {next && <Button onClick={() => run(async () => { const got = await getTeam(period, scope, sort, next); setMore({ key, people: [...(extra?.people ?? []), ...got.people], next: got.next_cursor }); })}>Load more</Button>}
        </>
      )}
      <Footer />
    </div>
  );
}
