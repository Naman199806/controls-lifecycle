"use client";
/** Line main › members (brief 128): who is on the line and what they may do. Contractors have an end date and lose
 *  access after it, on their own. The plant-wide switch "everyone can read every line" is on by default. The database
 *  decides what each person reads; this page only edits the list. */
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { addMember, getMembers, listPeople, removeMember, setEveryoneReads, updateMember } from "./api";
import { ROLE_LABEL, accessLabel, addErrors, roleHelp, sortMembers } from "./logic";
import { mockToday } from "./mock";
import type { LineMember, LineMemberRole, Person } from "./types";
import { Needs } from "@/features/write-access/needs";

const enc = encodeURIComponent;
const ROLES = Object.keys(ROLE_LABEL) as LineMemberRole[];
const today = () => mockToday();

function MemberRow({ m, canManage, onChanged }: { m: LineMember; canManage: boolean; onChanged: () => void }) {
  const [err, setErr] = useState<unknown>(null);
  const [until, setUntil] = useState(m.until ?? "");
  const label = accessLabel(m, today());
  const run = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); onChanged(); } catch (e) { setErr(e); } };
  return (
    <li className="grid gap-2 px-4 py-3 md:grid-cols-[1.3fr_1fr_1.4fr_auto] md:items-center">
      <div className="min-w-0">
        <p className="truncate text-sm font-semibold text-ink">{m.display_name}</p>
        <p className="text-xs text-ink-muted">{roleHelp(m.role)}</p>
      </div>
      {canManage ? (
        <Select aria-label={`Role of ${m.display_name}`} value={m.role} onChange={(e) => run(() => updateMember(m.id, { role: e.target.value as LineMemberRole, ...(e.target.value === "contractor" && !m.until ? { until: today() } : {}) }))}>
          {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
        </Select>
      ) : <Badge>{ROLE_LABEL[m.role]}</Badge>}
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={label.tone === "danger" ? "danger" : label.tone === "warn" ? "accent" : "neutral"}>{label.text}</Badge>
        {canManage && m.role === "contractor" && (
          <>
            <Input type="date" aria-label={`End date of ${m.display_name}`} className="w-auto" value={until} min={today()} onChange={(e) => setUntil(e.target.value)} />
            <Button size="sm" disabled={!until || until === m.until} onClick={() => run(() => updateMember(m.id, { until }))}>Save end date</Button>
          </>
        )}
      </div>
      {canManage ? <Button size="sm" variant="ghost" aria-label={`Remove ${m.display_name}`} onClick={() => run(() => removeMember(m.id))}>Remove</Button> : <span />}
      {err != null && <div className="md:col-span-4"><ErrorNotice error={err} /></div>}
    </li>
  );
}

function AddForm({ lineId, people, taken, onAdded }: { lineId: string; people: Person[]; taken: Set<string>; onAdded: () => void }) {
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState<LineMemberRole>("engineer");
  const [until, setUntil] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const who = people.find((p) => p.user_id === userId);
  const form = { user_id: userId, role, display_name: who?.name ?? "", until: until || null };
  const problems = addErrors(form, today());
  const free = people.filter((p) => !taken.has(p.user_id));
  const submit = async () => {
    setBusy(true); setErr(null);
    try { await addMember(lineId, form); setUserId(""); setUntil(""); onAdded(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return (
    <Card aria-label="Add a person">
      <CardHeader title="Add a person" subtitle="Pick a company member and a role. Contractors need an end date." />
      <div className="grid gap-3 px-4 py-3 md:grid-cols-[1.2fr_1fr_1fr_auto] md:items-end">
        <Field label="Person">
          <Select aria-label="Person" value={userId} onChange={(e) => setUserId(e.target.value)}>
            <option value="">Choose…</option>
            {free.map((p) => <option key={p.user_id} value={p.user_id}>{p.name} ({p.role})</option>)}
          </Select>
        </Field>
        <Field label="Role" hint={roleHelp(role)}>
          <Select aria-label="Role" value={role} onChange={(e) => setRole(e.target.value as LineMemberRole)}>
            {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </Select>
        </Field>
        <Field label={role === "contractor" ? "Last day of access" : "End date (optional)"}>
          <Input type="date" aria-label="End date" min={today()} value={until} onChange={(e) => setUntil(e.target.value)} />
        </Field>
        <Button variant="primary" disabled={busy || problems.length > 0} onClick={submit}>Add to line</Button>
      </div>
      {userId !== "" && problems.length > 0 && <p role="alert" className="px-4 pb-3 text-sm text-danger">{problems.join(" ")}</p>}
      {err != null && <div className="px-4 pb-3"><ErrorNotice error={err} /></div>}
    </Card>
  );
}

function Body({ lineId }: { lineId: string }) {
  const [tick, setTick] = useState(0);
  const bump = () => setTick((t) => t + 1);
  const res = useLoad(async () => ({ data: await getMembers(lineId), people: await listPeople() }), [lineId, tick]);
  const [err, setErr] = useState<unknown>(null);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={4} label="Loading members" />;
  const { data, people } = res.data;
  const members = sortMembers(data.members);
  const toggle = async () => { setErr(null); try { await setEveryoneReads(!data.everyone_reads_every_line); bump(); } catch (e) { setErr(e); } };
  return (
    <div className="space-y-4">
      {data.expiring_soon.length > 0 && (
        <div role="status" className="rounded border border-accent bg-accent-soft px-4 py-2 text-sm text-ink">
          {data.expiring_soon.map((m) => `${m.display_name}: ${accessLabel(m, today()).text.toLowerCase()}`).join(" · ")}
        </div>
      )}
      <Card aria-label="Who can read this line">
        <CardHeader title="Who can read this line" subtitle={`${members.length} ${members.length === 1 ? "person" : "people"}`} />
        {members.length === 0
          ? <p className="px-4 py-3 text-sm text-ink-muted">Nobody is listed yet. While the plant-wide switch below is on, everyone in the plant still reads this line.</p>
          : <ul className="divide-y divide-line">{members.map((m) => <MemberRow key={`${m.id}-${m.until}-${m.role}`} m={m} canManage={data.can_manage} onChanged={bump} />)}</ul>}
      </Card>
      {data.can_manage && <AddForm lineId={lineId} people={people} taken={new Set(data.members.map((m) => m.user_id))} onAdded={bump} />}
      <Card aria-label="Plant-wide access">
        <CardHeader title="Everyone in the plant can read every line" subtitle="On by default, so nothing changes until you decide. Off: only owners, admins and the people listed on a line read its line main." />
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <p className="text-sm text-ink">{data.everyone_reads_every_line ? "On: every member can read every line." : "Off: only listed people, owners and admins can read a line."}</p>
          <Needs action="company.settings"><Button disabled={!data.can_manage} onClick={toggle}>{data.everyone_reads_every_line ? "Turn off" : "Turn on"}</Button></Needs>
        </div>
        {!data.can_manage && <p className="px-4 pb-3 text-xs text-ink-faint">Only company owners and admins change this.</p>}
        {err != null && <div className="px-4 pb-3"><ErrorNotice error={err} /></div>}
      </Card>
    </div>
  );
}

function Inner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => { const line = await getLine(id); return { line, plant: await getPlant(line.plant_id) }; }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${enc(plant.id)}` },
        { label: line.name, href: `/lines/${enc(line.id)}` },
        { label: "Line main", href: `/lines/${enc(line.id)}/hub` },
        { label: "Members" },
      ]} />
      <PageHeader eyebrow={line.name} title="Line members" description="Who reads this line's main, and for contractors, until when." />
      <LineTabs lineId={line.id} />
      <Body lineId={line.id} />
    </div>
  );
}

export default function LineMembersPage() {
  return <Suspense fallback={<SkeletonRows rows={6} label="Loading line" />}><Inner /></Suspense>;
}
