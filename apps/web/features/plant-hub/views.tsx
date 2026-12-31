"use client";
/** The hub tabs (brief 234), shared by the plant, company and department pages. Read-only; every figure comes from the
 *  brief that owns it (219 roll-ups, 224 KPIs, 225 goals, 226 departments, 227 queues, 223 org). */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { MetricCard } from "@/components/metric/metric-card";
import { MetricValue } from "@/components/metric/metric-value";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, EmptyState, Stat } from "@/components/ui/primitives";
import { listGoals } from "@/features/goals/api";
import { StatusBadge } from "@/features/goals/goal-panel";
import { buildTree, targetLine } from "@/features/goals/logic";
import { getPlantView } from "@/features/my-team/api";
import { Goals } from "@/features/my-team/bits";
import { getHealth, getOrg } from "@/features/org/api";
import { OrgTree } from "@/features/org/tree";
import type { PositionView } from "@/features/org/types";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";
import { getPlantOverview } from "@/features/rollup/api";
import { fromRatio } from "@/features/metric-source/format";
import { STATUS_LABEL, STATUS_TONE } from "@/features/rollup/logic";
import type { PlantOverview } from "@/features/rollup/types";
import { BiggestLosses, Excluded, LineTable, TotalTiles, WhereToHelp } from "@/features/rollup/views";
import { getQueue } from "./api";
import {
  departmentHref, departmentsAtRisk, goalsUnder, lineCards, lineHref, linesOf, machineHref, ownerHref, peopleWhere,
  scorecardHref, topLosses, type LineCard,
} from "./logic";
import type { Hub, HubLine } from "./types";
import { MayRead, NotForYou, useMayRead, useReads } from "@/features/access/may-read";

const loading = (label: string) => <SkeletonRows rows={5} label={label} />;
const link = "inline-flex min-h-11 items-center underline md:min-h-0";

/** 219's view of each plant. A plant the viewer may not open (403) is reported, not hidden. */
export function useOverviews(plantIds: string[]) {
  const may = useReads();
  return useLoad(async () => !may ? new Promise<never>(() => {}) : Promise.all(plantIds.map(async (id) => {
    if (!may(`/plants/${id}/overview`)) return { id, data: null as PlantOverview | null, error: null as unknown };   // brief 386: not asked
    try { return { id, data: await getPlantOverview(id), error: null as unknown }; }
    catch (error) { return { id, data: null as PlantOverview | null, error }; }
  })), [plantIds.join(","), !!may]);   // useLoad compares deps as JSON: a function reads as null
}

/* ---------- Overview ---------- */

function CostOfDowntime({ hub }: { hub: Hub }) {
  const rows = hub.kpis.filter((k) => k.kpi_key === "cost_of_downtime");
  const value = rows.length && rows.every((k) => k.value != null) ? rows.reduce((n, k) => n + (k.value as number), 0) : null;
  return (
    <div data-testid="cost-of-downtime">
      <MetricCard kpi="cost_of_downtime" value={value} period={rows[0] ? `Week of ${rows[0].period_start}` : undefined}
        hint={rows[0]?.feed_hint || "Needs the stop log and a cost per hour on the machines"}>
        {value != null && `Week of ${rows[0].period_start}`}
      </MetricCard>
    </div>
  );
}

function AtRisk({ plantId }: { plantId: string }) {
  const { data, error } = useLoad(() => getPlantView(plantId), [plantId]);
  return (
    <Card data-testid="departments-at-risk">
      <CardHeader title="Departments at risk" subtitle="A goal at risk or off track, or something slipping." />
      {error != null ? <ErrorNotice error={error} /> : !data ? <p className="px-4 py-3 text-sm text-ink-muted">Loading…</p>
        : departmentsAtRisk(data.departments).length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No department is at risk.</p> : (
          <ul className="divide-y divide-line">{departmentsAtRisk(data.departments).map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
              <Link className={`${link} font-medium text-ink`} href={departmentHref(d.id, "overview", plantId)}>{d.name}</Link>
              <Goals counts={d.goals} /><span className="text-ink-muted">{d.slips} slipping</span>
            </li>
          ))}</ul>
        )}
    </Card>
  );
}

export function PlantOverviewTab({ hub, plantId }: { hub: Hub; plantId: string }) {
  const may = useMayRead(`/plants/${plantId}/overview`);
  const { data, error } = useLoad(() => (may ? getPlantOverview(plantId) : may === false ? Promise.resolve(null) : new Promise<never>(() => {})), [plantId, may]);
  return (
    <>
    {/* Brief 239: goals and departments load behind the placeholder, so the totals above do not push them down. */}
    {!data && error == null && may !== false && <PageSkeleton shape="detail" label="Loading lines" />}
    <div className={data || error != null || may === false ? "space-y-4" : "hidden"}>
      {may === false && <NotForYou />}
      {error != null ? <ErrorNotice error={error} /> : data && (
        <>
          <TotalTiles totals={data.totals} counted={`${data.totals.lines_counted} trusted line(s)`} />
          <CostOfDowntime hub={hub} />
          <Excluded title="Left out of the totals: data not yet trusted"
            items={data.totals.excluded.map((x) => ({ id: x.line_id, name: x.name, reasons: x.reasons }))} />
          {data.totals.no_data.length > 0 && <p className="text-xs text-ink-muted">No data this week: {data.totals.no_data.join(", ")}.</p>}
          {data.truncated && <p className="text-xs text-danger">Only the first 200 lines are shown.</p>}
        </>
      )}
      <Card data-testid="plant-goals">
        <CardHeader title="Plant goals" subtitle="KPIs against their targets." />
        <GoalRows ownerIds={hub.goal_owner_ids.length ? hub.goal_owner_ids.slice(0, 1) : [plantId]} cascade={false} empty="No plant goals yet." />
      </Card>
      <MayRead read={`/my-team/departments?plant_id=${plantId}`}><AtRisk plantId={plantId} /></MayRead>
      {data && (
        <>
          <LineTable rows={data.lines} />
          <WhereToHelp rows={data.help} />
          <BiggestLosses losses={topLosses(data.losses)} />
        </>
      )}
    </div>
    </>
  );
}

/* ---------- Lines ---------- */

export function Owners({ line, me }: { line: HubLine; me: string }) {
  if (line.owners.length === 0) return <p className="text-sm text-danger">No owner</p>;
  return (
    <ul className="text-sm">{line.owners.map((o) => {
      const href = ownerHref(o, me);
      return (
        <li key={o.user_id} className="flex flex-wrap items-center gap-x-2">
          <span className="text-ink-muted">Owner</span>
          {href ? <Link className={`${link} font-medium text-ink`} href={href}>{o.name}</Link> : <span className="font-medium text-ink">{o.name}</span>}
          {o.department_id && <Link className={link} href={departmentHref(o.department_id)}>{o.department_name}</Link>}
        </li>
      );
    })}</ul>
  );
}

/** A simple local line card; brief 233's replaces it when it merges. */
function HubLineCard({ card, me }: { card: LineCard; me: string }) {
  const { line, row, topLoss } = card;
  return (
    <li data-testid="line-card" data-line={line.line_id} className="space-y-2 rounded-lg border border-line bg-surface p-4 shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link className={`${link} font-semibold text-ink`} href={lineHref(line.line_id)}>{line.name}</Link>
        {row && <Badge tone={STATUS_TONE[row.status] ?? "neutral"}>{STATUS_LABEL[row.status] ?? row.status}</Badge>}
      </div>
      <Owners line={line} me={me} />
      {row ? (
        <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
          <dt className="text-ink-muted">OEE</dt><dd className="text-right tabular-nums"><MetricValue kpi="oee" value={fromRatio(row.oee)} owner={{ id: line.line_id, name: line.name }} period={row.week} /></dd>
          <dt className="text-ink-muted">Downtime this week</dt><dd className="text-right tabular-nums"><MetricValue kpi="downtime_minutes" value={row.downtime_minutes} owner={{ id: line.line_id, name: line.name }} period={row.week} /></dd>
          <dt className="text-ink-muted">Biggest loss</dt><dd className="text-right">{topLoss ? <>{topLoss.label}, <MetricValue kpi="downtime_minutes" value={topLoss.minutes} period={row.week} /></> : "No data yet"}</dd>
          <dt className="text-ink-muted">Stop minutes with a reason</dt><dd className="text-right tabular-nums">{row.coverage_pct == null ? "No data yet" : <MetricValue kpi="reason_coverage" value={row.coverage_pct} owner={{ id: line.line_id, name: line.name }} period={row.week} />}</dd>
          <dt className="text-ink-muted">Overdue tickets</dt><dd className="text-right tabular-nums">{row.overdue_tickets}</dd>
          <dt className="text-ink-muted">Projects at risk</dt><dd className="text-right tabular-nums">{row.projects_at_risk}</dd>
        </dl>
      ) : <p className="text-sm text-ink-muted">No figures to show for this line.</p>}
      {line.machines.length > 0 && (
        <details className="text-sm">
          <summary className="min-h-11 cursor-pointer py-2 text-ink-muted md:min-h-0">Machines ({line.machines.length})</summary>
          <ul>{line.machines.map((m) => <li key={m.id}><Link className={link} href={machineHref(m.id)}>{m.name}</Link></li>)}</ul>
        </details>
      )}
    </li>
  );
}

export function LineCards({ hub, lines }: { hub: Hub; lines: HubLine[] }) {
  const overviews = useOverviews([...new Set(lines.map((l) => l.plant_id))]);
  if (lines.length === 0) return <NextStep step="connectLine" title="No lines" why="Stops, losses and owners are all kept by line." />;
  if (!overviews.data) return loading("Loading lines");
  const got = overviews.data.flatMap((o) => (o.data ? [o.data] : []));
  const failed = overviews.data.find((o) => o.error != null);
  const cards = lineCards(lines, got.flatMap((d) => d.lines),
    { big_losses: got.flatMap((d) => d.losses.big_losses), reasons: [], total_minutes: 0 });
  const plants = [...new Set(lines.map((l) => l.plant_id))];
  return (
    <div className="space-y-4">
      {failed && <ErrorNotice error={failed.error} />}
      {plants.map((p) => (
        <section key={p} aria-label={`Lines of ${lines.find((l) => l.plant_id === p)!.plant_name}`} className="space-y-2">
          {plants.length > 1 && <h2 className="text-sm font-semibold text-ink">{lines.find((l) => l.plant_id === p)!.plant_name}</h2>}
          <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {cards.filter((c) => c.line.plant_id === p).map((c) => <HubLineCard key={c.line.line_id} card={c} me={hub.me} />)}
          </ul>
        </section>
      ))}
    </div>
  );
}

/* ---------- Departments ---------- */

function PlantDepartments({ hub, plantId }: { hub: Hub; plantId: string }) {
  const may = useReads();
  const view = useLoad(async () => {
    if (!may) return new Promise<never>(() => {});
    if (!may(`/my-team/departments?plant_id=${plantId}`)) return [];             // not yours to see: names and lines still show
    try { return (await getPlantView(plantId)).departments; } catch { return []; }
  }, [plantId, !!may]);
  const queues = useLoad(async () => !may ? new Promise<never>(() => {}) : Object.fromEntries(await Promise.all(
    hub.departments.filter((d) => may(`/departments/${d.key}/work`)).map(async (d) => [d.key, await getQueue(d.key, plantId)] as const))), [plantId, hub.departments.length, !!may]);
  return (
    <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
      {hub.departments.map((d) => {
        const roll = view.data?.find((r) => r.id === d.id);
        const queue = queues.data?.[d.key];
        const lines = linesOf(hub.lines.filter((l) => l.plant_id === plantId), d);
        return (
          <li key={d.id} data-testid="hub-department" data-department={d.key} className="space-y-2 rounded-lg border border-line bg-surface p-4 text-sm shadow-card">
            <Link className={`${link} font-semibold text-ink`} href={departmentHref(d.id, "overview", plantId)}>{d.name}</Link>
            {roll ? (
              <>
                <Goals counts={roll.goals} />
                <p className="text-xs text-ink-muted">{roll.people} {roll.people === 1 ? "person" : "people"} · {roll.slips} slipping</p>
                <ul className="text-xs text-ink-muted">{roll.kpis.map((k) => (
                  <li key={k.key}>{k.name}: {k.owners} owner{k.owners === 1 ? "" : "s"}{k.worsening ? `, ${k.worsening} worsening` : ""}{k.no_data ? `, ${k.no_data} with no data yet` : ""}</li>
                ))}</ul>
              </>
            ) : <p className="text-xs text-ink-muted">Goals and KPIs: no data yet.</p>}
            <p className="text-xs text-ink-muted">Queue: {queue ? `${queue.open} open, ${queue.breached} past due` : "no data yet"}</p>
            <p className="text-xs">
              <span className="text-ink-muted">Lines: </span>
              {lines.length === 0 ? <span className="text-ink-muted">none owned</span>
                : lines.map((l) => <Link key={l.line_id} className={`${link} mr-2`} href={lineHref(l.line_id)}>{l.name}</Link>)}
            </p>
          </li>
        );
      })}
    </ul>
  );
}

export function DepartmentsTab({ hub, plantIds }: { hub: Hub; plantIds: string[] }) {
  return (
    <div className="space-y-4">
      {plantIds.map((p) => (
        <section key={p} className="space-y-2">
          {plantIds.length > 1 && <h2 className="text-sm font-semibold text-ink">{hub.plants.find((x) => x.id === p)?.name}</h2>}
          <PlantDepartments hub={hub} plantId={p} />
        </section>
      ))}
    </div>
  );
}

/* ---------- Goals ---------- */

/** `ownerIds` null: every goal the viewer may see (the company). */
export function GoalRows({ ownerIds, cascade = true, empty = "No goals here yet." }: { ownerIds: string[] | null; cascade?: boolean; empty?: string }) {
  const { data, error } = useLoad(() => listGoals(""), []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <p className="px-4 py-3 text-sm text-ink-muted">Loading goals…</p>;
  const goals = !ownerIds ? data.goals : cascade ? goalsUnder(data.goals, ownerIds) : data.goals.filter((g) => ownerIds.includes(g.owner_id));
  if (goals.length === 0) return <div className="p-4"><NextStep step="setGoal" title={empty} why="A goal shows whether the work here is moving the number that matters." /></div>;
  return (
    <ul aria-label="Goal cascade" className="divide-y divide-line">
      {buildTree(goals).map(({ goal, depth }) => (
        <li key={goal.id} data-depth={depth} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 pr-4 text-sm"
          style={{ paddingLeft: `${1 + Math.min(depth, 6) * 1.1}rem` }}>
          <StatusBadge goal={goal} />
          <Link href="/goals" className="min-w-0 flex-1 basis-48">
            <span className="block font-medium text-ink">{goal.owner_name}: {goal.title}</span>
            <span className="block text-xs text-ink-muted">{targetLine(goal)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/* ---------- People ---------- */

export function PeopleTab({ me, keep }: { me: string; keep: (p: PositionView) => boolean }) {
  const router = useRouter();
  const { data, error } = useLoad(getOrg, []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return loading("Loading people");
  // GET /org only sends the people you may see (223), so everyone shown can be opened.
  const positions = peopleWhere(data.positions, keep);
  if (positions.length === 0) return <NextStep step="importOrg" title="Nobody to show" why="You see yourself and the people who report to you, as the org chart places them." />;
  return <OrgTree positions={positions} departments={data.departments} canEdit={false} onMove={() => {}}
    onOpen={(p) => { if (p.user_id) router.push(scorecardHref(p.user_id, data.me.user_id || me)); }} />;
}

/* ---------- Health ---------- */

function Gap({ title, items }: { title: string; items: { id: string; label: string; href?: string }[] }) {
  return (
    <section aria-label={title} className="rounded-lg border border-line bg-surface px-4 py-3">
      <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">{title} <Badge tone={items.length ? "danger" : "success"}>{items.length}</Badge></h2>
      <ul className="mt-2 space-y-1 text-sm text-ink-muted">
        {items.map((i) => <li key={i.id}>{i.href ? <Link className={link} href={i.href}>{i.label}</Link> : i.label}</li>)}
      </ul>
    </section>
  );
}

export function HealthTab({ hub, plantIds }: { hub: Hub; plantIds: string[] }) {
  const overviews = useOverviews(plantIds);
  const may = useReads();
  const org = useLoad(async () => {
    if (!may) return new Promise<never>(() => {});
    try { const [health, view] = await Promise.all([may("/org/health") ? getHealth() : null, getOrg()]); return { health, view }; }
    catch { return { health: null, view: null }; }                 // owners, admins and operations only
  }, [!!may]);
  const unowned = hub.lines.filter((l) => l.owners.length === 0);
  const untrusted = (overviews.data ?? []).flatMap((o) => o.data?.lines.filter((l) => l.status !== "trusted") ?? []);
  const here = new Set(org.data?.view?.positions.filter((p) => !p.plant_id || plantIds.includes(p.plant_id)).map((p) => p.id));
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <Gap title="Lines with no owner" items={unowned.map((l) => ({ id: l.line_id, label: l.name, href: lineHref(l.line_id) }))} />
      {org.data?.health ? (
        <Gap title="Vacant positions" items={org.data.health.vacant_positions.filter((v) => here.has(v.position_id))
          .map((v) => ({ id: v.position_id, label: v.title }))} />
      ) : <p className="text-sm text-ink-muted">{org.data ? "Vacancies are shown to owners, admins and the operations role." : "Loading org health…"}</p>}
      {overviews.data ? (
        <Gap title="Lines whose data is not trusted" items={untrusted.map((l) => ({
          id: l.line_id, label: `${l.line_name}: ${l.trust_reasons.join("; ") || "No data this week"}`, href: `${lineHref(l.line_id)}/data-health`,
        }))} />
      ) : loading("Loading data trust")}
    </div>
  );
}
