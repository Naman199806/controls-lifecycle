"use client";
/** Line main › stewards (brief 121): owner, backups and reviewers of the line, safety reviewers, and away dates. While
 *  the owner is away, reviews and questions go to the backup automatically (rules.review_routing). A list with no
 *  backup saves, with a warning until one is set. */
import { Suspense, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getStewards, listPeople, saveStewards, setAway } from "./api";
import { ROLE_LABEL, stewardErrors, stewardWarnings } from "./logic";
import { LineHubFrame } from "./shared";
import type { Person, StewardIn, StewardRole, Stewards } from "./types";

function Editor({ lineId, initial, people }: { lineId: string; initial: Stewards; people: Person[] }) {
  const [list, setList] = useState<StewardIn[]>(initial.stewards.map((s) => ({ user_id: s.user_id, role: s.role, display_name: s.display_name, safety_reviewer: s.safety_reviewer, away_from: s.away_from, away_until: s.away_until })));
  const [saved, setSaved] = useState<Stewards | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [add, setAdd] = useState("");
  const errors = stewardErrors(list);
  const warnings = stewardWarnings(list);
  const set = (i: number, patch: Partial<StewardIn>) => setList((l) => l.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const candidates = people.filter((p) => !list.some((s) => s.user_id === p.user_id));
  return (
    <Card aria-label="Stewards">
      <CardHeader title="Stewards" subtitle="One owner, at least one backup, optional reviewers" />
      <ul className="divide-y divide-line">
        {list.map((s, i) => (
          <li key={s.user_id} className="grid gap-2 px-4 py-3 md:grid-cols-[1.2fr_0.8fr_1fr_1fr_auto] md:items-end">
            <Field label="Name"><Input aria-label={`Name of steward ${i + 1}`} value={s.display_name} onChange={(e) => set(i, { display_name: e.target.value })} /></Field>
            <Field label="Role">
              <Select aria-label={`Role of ${s.display_name}`} value={s.role} onChange={(e) => set(i, { role: e.target.value as StewardRole })}>
                {(Object.keys(ROLE_LABEL) as StewardRole[]).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
              </Select>
            </Field>
            <Field label="Away from"><Input type="date" aria-label={`${s.display_name} away from`} value={s.away_from ?? ""} onChange={(e) => set(i, { away_from: e.target.value || null })} /></Field>
            <Field label="Away until"><Input type="date" aria-label={`${s.display_name} away until`} value={s.away_until ?? ""} onChange={(e) => set(i, { away_until: e.target.value || null })} /></Field>
            <div className="flex items-center gap-2 pb-1">
              <label className="flex min-h-[40px] items-center gap-1.5 text-xs text-ink-muted">
                <input type="checkbox" checked={s.safety_reviewer} onChange={(e) => set(i, { safety_reviewer: e.target.checked })} /> Safety reviewer
              </label>
              <Button size="sm" variant="ghost" aria-label={`Remove ${s.display_name}`} onClick={() => setList((l) => l.filter((_, j) => j !== i))}>Remove</Button>
            </div>
          </li>
        ))}
      </ul>
      <div className="flex flex-col gap-2 border-t border-line px-4 py-3 sm:flex-row sm:items-end">
        <Field label="Add a person">
          <Select aria-label="Add a person" value={add} onChange={(e) => setAdd(e.target.value)}>
            <option value="">Choose…</option>
            {candidates.map((p) => <option key={p.user_id} value={p.user_id}>{p.name} ({p.role})</option>)}
          </Select>
        </Field>
        <Button disabled={!add} onClick={() => {
          const p = people.find((x) => x.user_id === add);
          if (!p) return;
          setList((l) => [...l, { user_id: p.user_id, display_name: p.name, role: l.some((s) => s.role === "owner") ? (l.some((s) => s.role === "backup") ? "reviewer" : "backup") : "owner", safety_reviewer: false, away_from: null, away_until: null }]);
          setAdd("");
        }}>Add</Button>
      </div>
      <div className="space-y-2 border-t border-line px-4 py-3">
        {errors.map((e) => <p key={e} className="text-sm text-danger">{e}</p>)}
        {warnings.map((w) => <p key={w} role="status" className="rounded-md bg-accent-soft px-3 py-2 text-sm text-accent-strong">{w}</p>)}
        {saved && <p role="status" className="text-sm text-success">Saved.{saved.covering ? ` ${saved.covering.display_name} is covering today.` : ""}</p>}
        {err != null && <ErrorNotice error={err} />}
        <Button variant="primary" disabled={busy || errors.length > 0} onClick={async () => {
          setBusy(true); setErr(null); setSaved(null);
          try { setSaved(await saveStewards(lineId, list)); } catch (e) { setErr(e); } finally { setBusy(false); }
        }}>Save stewards</Button>
      </div>
    </Card>
  );
}

function MyAway({ lineId, st, people, onSaved }: { lineId: string; st: Stewards; people: Person[]; onSaved: () => void }) {
  const [who, setWho] = useState(st.stewards[0]?.user_id ?? "");
  const cur = st.stewards.find((s) => s.user_id === who);
  const [from, setFrom] = useState(cur?.away_from ?? "");
  const [until, setUntil] = useState(cur?.away_until ?? "");
  const [err, setErr] = useState<unknown>(null);
  if (!st.stewards.length) return null;
  return (
    <Card aria-label="Away mode" className="space-y-3 px-4 py-3">
      <h2 className="text-sm font-semibold text-ink">Away mode</h2>
      <p className="text-sm text-ink-muted">While the owner is away, reviews and questions route to the backup, and the line page says who is covering.</p>
      <Field label="Steward">
        <Select aria-label="Steward going away" value={who} onChange={(e) => { setWho(e.target.value); const s = st.stewards.find((x) => x.user_id === e.target.value); setFrom(s?.away_from ?? ""); setUntil(s?.away_until ?? ""); }}>
          {st.stewards.map((s) => <option key={s.user_id} value={s.user_id}>{s.display_name} ({ROLE_LABEL[s.role]})</option>)}
        </Select>
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="From"><Input type="date" aria-label="Away from" value={from} onChange={(e) => setFrom(e.target.value)} /></Field>
        <Field label="Until"><Input type="date" aria-label="Away until" value={until} onChange={(e) => setUntil(e.target.value)} /></Field>
      </div>
      {err != null && <ErrorNotice error={err} />}
      <div className="flex gap-2">
        <Button variant="primary" onClick={async () => { setErr(null); try { await setAway(lineId, who, from || null, until || null); onSaved(); } catch (e) { setErr(e); } }}>Set away</Button>
        <Button onClick={async () => { setErr(null); try { await setAway(lineId, who, null, null); setFrom(""); setUntil(""); onSaved(); } catch (e) { setErr(e); } }}>I&apos;m back</Button>
      </div>
      {people.length === 0 && <Badge>Members list unavailable</Badge>}
    </Card>
  );
}

function Body({ lineId, tick, bump }: { lineId: string; tick: number; bump: () => void }) {
  const res = useLoad(async () => ({ st: await getStewards(lineId), people: await listPeople() }), [lineId, tick]);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={4} label="Loading stewards" />;
  const { st, people } = res.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
      <Editor key={tick} lineId={lineId} initial={st} people={people} />
      <div className="space-y-4">
        <MyAway key={`a${tick}`} lineId={lineId} st={st} people={people} onSaved={bump} />
        <Card className="px-4 py-3 text-sm">
          <p className="text-ink">{st.ask ? `Questions today: ${st.ask.display_name}` : "Nobody can answer questions today."}</p>
          {st.covering && <p className="text-ink-muted">{st.covering.display_name} is covering for the owner.</p>}
          <p className="mt-1 text-xs text-ink-faint">Rule verdict · {st.source}</p>
        </Card>
      </div>
    </div>
  );
}

function Inner() {
  const [tick, setTick] = useState(0);
  const bump = () => setTick((t) => t + 1);
  return (
    <LineHubFrame title="Stewards and away" crumbs={[{ label: "Stewards" }]} onViewer={bump}
      description="Who owns this line's knowledge, who covers when they are away, and who signs off safety content.">
      {(lineId) => <Body lineId={lineId} tick={tick} bump={bump} />}
    </LineHubFrame>
  );
}

export default function StewardsPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
