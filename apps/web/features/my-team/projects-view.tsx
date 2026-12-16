"use client";
/** /team/projects: every project under me as a table, board or timeline, grouped by person, department, line or goal.
 *  Read-only here (edit a project on its own page); the timeline positions are brief 201's own (board-logic). */
import Link from "next/link";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, PageHeader, Select, Table, Td, Th, cx } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { useHealth } from "@/features/project-health/api";
import { timelineLayout } from "@/features/projects/board-logic";
import type { Row } from "@/features/projects/board-types";
import { STATUS_LABEL } from "@/features/projects/logic";
import type { Status } from "@/features/projects/types";
import { getTeamProjects, TEAM_USES_API } from "./api";
import { Health, projectHref } from "./bits";
import { dateText, GROUP_LABEL, groupProjects, HEALTH_COLUMNS, type GroupBy, type ProjectGroup } from "./logic";
import type { TeamProject } from "./types";

type Layout = "table" | "board" | "timeline";
const LAYOUTS: [Layout, string][] = [["table", "Table"], ["board", "Board"], ["timeline", "Timeline"]];
const status = (s: string) => STATUS_LABEL[s as Status] ?? s;

function Title({ p }: { p: TeamProject }) {
  return (
    <>
      <Link href={projectHref(p.id)} className="font-medium text-ink underline">{p.title}</Link>
      {p.via === "dotted" && <> <Badge tone="info">Dotted line</Badge></>}
      {p.risk_reason && <p className="text-xs text-danger">{p.risk_reason}</p>}
    </>
  );
}

function ProjectTable({ groups }: { groups: ProjectGroup[] }) {
  return (
    <Table aria-label="Projects">
      <thead><tr><Th>Project</Th><Th>Owner</Th><Th>Line</Th><Th>Status</Th><Th>Health</Th><Th>Due</Th></tr></thead>
      {groups.map((g) => (
        <tbody key={g.key}>
          <tr><th colSpan={6} scope="colgroup" className="bg-surface-sunken px-3 py-1.5 text-left text-xs font-semibold text-ink">{g.label} ({g.items.length})</th></tr>
          {g.items.map((p) => (
            <tr key={p.id} data-testid="project-row">
              <Td className="min-w-56"><Title p={p} /></Td><Td>{p.owner_name}</Td><Td>{p.line_name}</Td><Td>{status(p.status)}</Td>
              <Td><Health health={p.health} /></Td><Td className="whitespace-nowrap">{dateText(p.due_date)}</Td>
            </tr>
          ))}
        </tbody>
      ))}
    </Table>
  );
}

function ProjectBoard({ groups }: { groups: ProjectGroup[] }) {
  return (
    <div className="space-y-4">
      {groups.map((g) => (
        <section key={g.key} aria-label={g.label}>
          <h2 className="mb-1 text-sm font-semibold text-ink">{g.label}</h2>
          <div className="flex snap-x gap-3 overflow-x-auto md:grid md:grid-cols-4">
            {HEALTH_COLUMNS.map(([key, label]) => {
              const cards = g.items.filter((p) => (p.health ?? "") === key);
              return (
                <div key={key} data-testid="board-column" className="w-64 shrink-0 snap-start rounded-lg bg-surface-sunken p-2 md:w-auto">
                  <p className="px-1 text-xs font-semibold text-ink-muted">{label} ({cards.length})</p>
                  <ul className="mt-1 space-y-2">
                    {cards.map((p) => (
                      <li key={p.id} data-testid="project-card" className="rounded-md border border-line bg-surface p-3 text-sm shadow-sm">
                        <Title p={p} /><p className="text-xs text-ink-muted">{p.owner_name} · {p.line_name} · {status(p.status)} · due {dateText(p.due_date)}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

const asRow = (p: TeamProject) => ({ id: p.id, start_on: p.start_date, due_on: p.due_date, done: p.status === "done" }) as Row;

function ProjectTimeline({ groups, items }: { groups: ProjectGroup[]; items: TeamProject[] }) {
  const today = new Date().toISOString().slice(0, 10);
  const t = timelineLayout(items.map(asRow), [], [], "month", today);
  const bars = new Map(t.bars.map((b) => [b.id, b]));
  return (
    <Card className="overflow-x-auto p-3">
      <p className="mb-2 text-xs text-ink-muted">{t.lo} to {t.hi}. The line marks today.</p>
      <div className="min-w-[44rem]">
        {groups.map((g) => (
          <section key={g.key} aria-label={g.label}>
            <h2 className="mt-2 text-xs font-semibold text-ink">{g.label}</h2>
            {g.items.map((p) => {
              const b = bars.get(p.id);
              return (
                <div key={p.id} data-testid="timeline-row" className="grid grid-cols-[14rem_1fr] items-center gap-3 border-b border-line/60 py-1">
                  <Link href={projectHref(p.id)} className="truncate text-sm text-ink underline">{p.title}</Link>
                  <div className="relative h-6">
                    {t.today !== null && <span aria-hidden style={{ left: `${t.today}%` }} className="absolute inset-y-0 w-px bg-danger/60" />}
                    {b ? (
                      <span role="img" aria-label={`${p.title}: ${p.start_date ?? "no start"} to ${p.due_date ?? "no due date"}`} style={{ left: `${b.left}%`, width: `${b.width}%` }}
                        className={cx("absolute top-1 h-4 min-w-2 rounded", b.done ? "bg-success" : b.overdue ? "bg-danger" : "bg-accent")} />
                    ) : <span className="text-xs text-ink-faint">No dates</span>}
                  </div>
                </div>
              );
            })}
          </section>
        ))}
      </div>
    </Card>
  );
}

export function TeamProjectsView() {
  const [layout, setLayout] = useState<Layout>("table");
  const [by, setBy] = useState<GroupBy>("person");
  const { data, error } = useLoad(getTeamProjects, []);
  // Brief 238: health comes from the facts; the owner's last post stays only where no facts are known.
  const facts = useHealth((data ?? []).map((p) => p.id));
  const projects = (data ?? []).map((p) => {
    const f = facts[p.id];
    return f ? { ...p, health: f.health, risk_reason: f.health && f.health !== "on_track" ? f.reason : null } : p;
  });
  const groups = groupProjects(projects, by);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <Breadcrumbs items={[{ label: "My team", href: "/team" }, { label: "Projects" }]} />
      <PageHeader title="Projects under me" description="Every project owned by someone under you, and work on your lines or projects from a dotted line."
        actions={!TEAM_USES_API ? <Badge tone="info">Sample data</Badge> : undefined} />
      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label="View" className="flex gap-1">
          {LAYOUTS.map(([v, l]) => <Button key={v} variant={layout === v ? "primary" : "secondary"} aria-pressed={layout === v} onClick={() => setLayout(v)}>{l}</Button>)}
        </div>
        <label className="flex items-center gap-2 text-sm text-ink">Group by
          <Select aria-label="Group by" value={by} className="w-auto" onChange={(e) => setBy(e.target.value as GroupBy)}>
            {Object.entries(GROUP_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
        </label>
      </div>
      {error != null ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={5} label="Loading projects" />
        : data.length === 0 ? <EmptyState title="No projects yet" body="Projects owned by people under you show here." />
          : layout === "table" ? <ProjectTable groups={groups} /> : layout === "board" ? <ProjectBoard groups={groups} />
            : <ProjectTimeline groups={groups} items={projects} />}
    </div>
  );
}
