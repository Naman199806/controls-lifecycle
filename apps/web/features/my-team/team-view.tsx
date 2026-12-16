"use client";
/** /team (brief 226): my direct reports or everyone under me, where things slip, departments, dotted line and my notes. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, PageHeader, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getRollup, getSharedNotes, getTeam, saveSharedNotes, setWeeklyNote, TEAM_USES_API } from "./api";
import { DepartmentCards, personHref, projectHref } from "./bits";
import { LEVEL_LABEL } from "./logic";
import { NotesBox } from "./notes-box";
import { PeopleTable } from "./people-table";
import type { PersonRow, TeamQuery } from "./types";

function Filter({ label, value, options, onChange }: { label: string; value: string | undefined; options: [string, string][]; onChange: (v: string | undefined) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm text-ink">{label}
      <Select aria-label={label} value={value ?? ""} className="w-auto" onChange={(e) => onChange(e.target.value || undefined)}>
        <option value="">All</option>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </Select>
    </label>
  );
}

export function TeamView() {
  const [query, setQuery] = useState<TeamQuery>({ scope: "direct" });
  const [more, setMore] = useState<{ key: string; rows: PersonRow[]; next: string | null } | null>(null);
  const [weekly, setWeekly] = useState<boolean | null>(null);
  const [error, setError] = useState<unknown>(null);
  const key = JSON.stringify(query);
  const team = useLoad(() => getTeam(query), [key]);
  const data = team.data;
  const extra = more?.key === key ? more : null;
  const rows = data ? [...data.rows, ...(extra?.rows ?? [])] : [];
  const next = extra ? extra.next : data?.next_cursor ?? null;
  const set = (patch: Partial<TeamQuery>) => setQuery((q) => ({ ...q, ...patch }));

  async function loadMore() {
    try {
      const page = await getTeam({ ...query, cursor: next! });
      setMore({ key, rows: [...(extra?.rows ?? []), ...page.rows], next: page.next_cursor });
    } catch (e) { setError(e); }
  }
  async function toggleWeekly(on: boolean) {
    try { setWeekly(await setWeeklyNote(on)); } catch (e) { setError(e); }
  }

  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader title="My team" description="Goals, KPIs, projects and open work of the people who report to you. In name order: people are not ranked."
        actions={<>
          {!TEAM_USES_API && <Badge tone="info">Sample data</Badge>}
          <ButtonLink href="/team/projects">Projects under me</ButtonLink>
          <ButtonLink href="/departments">Departments</ButtonLink>
          <ButtonLink href="/team/one-pagers">One-pagers</ButtonLink>
        </>} />
      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Who to show" className="flex gap-1">
          {([["direct", "Direct"], ["all", "Everyone under me"]] as const).map(([v, l]) => (
            <Button key={v} variant={query.scope === v ? "primary" : "secondary"} aria-pressed={query.scope === v} onClick={() => set({ scope: v })}>{l}</Button>
          ))}
        </div>
        {data && <Filter label="Department" value={query.department} options={data.departments.map((d) => [d.id, d.name])} onChange={(v) => set({ department: v })} />}
        {data && <Filter label="Plant" value={query.plant} options={data.plants.map((p) => [p.id, p.name])} onChange={(v) => set({ plant: v })} />}
        {data && data.levels.length > 0 && <Filter label="Level" value={query.level} options={data.levels.map((l) => [l, LEVEL_LABEL[l] ?? l])} onChange={(v) => set({ level: v })} />}
        {data && (
          <label className="flex min-h-11 items-center gap-2 text-sm text-ink md:min-h-0">
            <input type="checkbox" checked={weekly ?? data.weekly_note} onChange={(e) => toggleWeekly(e.target.checked)} />Send me a weekly note
          </label>
        )}
      </div>
      {error != null && <ErrorNotice error={error} />}
      {team.error != null ? <ErrorNotice error={team.error} /> : !data ? <SkeletonRows rows={5} label="Loading your team" /> : (
        <>
          {rows.length === 0 ? <EmptyState title="Nobody to show" body="Nobody under you matches. People report to you through the org chart." />
            : <PeopleTable key={key} rows={rows} expandable={query.scope === "direct"} />}
          {next && <Button onClick={loadMore}>Show more ({data.total} in all)</Button>}
          {data.dotted.length > 0 && (
            <Card data-testid="dotted">
              <CardHeader title="Dotted line" subtitle="People outside your chain working on your lines or projects. You see that work only." />
              <ul className="divide-y divide-line">
                {data.dotted.map((d) => (
                  <li key={`${d.user_id}-${d.target_id}`} className="px-4 py-2 text-sm">
                    <span className="font-medium text-ink">{d.name}</span>
                    <span className="text-ink-muted"> · {d.overdue_tickets} overdue ticket{d.overdue_tickets === 1 ? "" : "s"} there</span>
                    <ul className="mt-1 list-disc pl-5">{d.projects.map((p) => <li key={p.id}><Link className="underline" href={projectHref(p.id)}>{p.title}</Link></li>)}</ul>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}
      <Slipping />
      <MyNotes />
    </div>
  );
}

function Slipping() {
  const { data, error } = useLoad(getRollup, []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data || data.departments.length === 0) return null;
  return (
    <>
      <Card data-testid="slips">
        <CardHeader title="Where it is slipping" subtitle="A goal off track 2 check-ins running, a KPI worse 3 weeks running, or no check-in in 3 weeks." />
        {data.slips.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing meets these rules.</p> : (
          <ul className="divide-y divide-line">
            {data.slips.map((s) => (
              <li key={`${s.kind}-${s.ref}`} className="px-4 py-2 text-sm">
                <Link href={personHref(s.user_id)} className="font-medium text-ink underline">{s.name}</Link>
                <span className="text-ink-muted"> · {s.department}</span>
                <p className="text-ink">{s.reason}</p>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <h2 className="text-sm font-semibold text-ink">Departments under you</h2>
      <DepartmentCards departments={data.departments} />
    </>
  );
}

function MyNotes() {
  const { data } = useLoad(getSharedNotes, []);
  if (!data?.length) return null;
  return (
    <Card data-testid="my-notes">
      <CardHeader title="My 1:1 notes" subtitle="Each field is shared with that manager only." />
      <div className="space-y-4 px-4 py-3">
        {data.map((n) => <NotesBox key={n.leader_id} label={`Notes with ${n.leader_name}`} initial={n} save={(t, at) => saveSharedNotes(n.leader_id, t, at)} />)}
      </div>
    </Card>
  );
}
