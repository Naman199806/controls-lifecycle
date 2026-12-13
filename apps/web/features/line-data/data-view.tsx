"use client";
/**
 * Line data (brief 199): connect a line's data from the app. Add a source and test it, pick tags for each machine
 * (State, Good count, Reject count, Stop reason), watch live values for 30 s, see what the data gives you, and
 * see whether every mapped tag is still updating. Read-only toward the plant, always.
 */
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { KINDS, STATUS_TEXT, kindLabel, labelProblem } from "@/features/connections/logic";
import type { BrowseResult, ConnectionKind } from "@/features/connections/types";
import { useLoad } from "@/features/plants/use-load";
import { Notice } from "@/features/tenants/settings-ui";
import { SAMPLE_MODE, addSource, browseTags, loadSources, previewTick, saveMapping, testSource, type SourceView } from "./api";
import {
  ALARMS_NOTE, PREVIEW_EVERY_SECONDS, PREVIEW_SECONDS, READ_ONLY_LABEL, READ_ONLY_TEXT, SLOTS, ageText, groupTags,
  healthLines, lineChecklist, mapBody, mappingProblems, picksFromMap, previewRows, previewSummary, suggestPicks, testResult,
  type IdealRates, type Picks, type PreviewSample,
} from "./logic";

type Machine = { id: string; name: string };

export function ReadOnlyBadge() {
  return <span data-testid="read-only-label" title={READ_ONLY_TEXT}><Badge tone="success">{READ_ONLY_LABEL}</Badge></span>;
}

function AddSource({ lineId, lineName, onAdded }: { lineId: string; lineName: string; onAdded: (id: string) => void }) {
  const [kind, setKind] = useState<ConnectionKind>("opcua");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const problem = label ? labelProblem(label) : null;
  const info = KINDS.find((k) => k.kind === kind)!;
  return (
    <form className="grid gap-3 px-4 py-3 sm:grid-cols-[14rem_1fr_auto] sm:items-end" aria-label="Add a source" onSubmit={async (e) => {
      e.preventDefault();
      const bad = labelProblem(label);
      if (bad) { setError(new Error(bad)); return; }
      setBusy(true); setError(null);
      try { const c = await addSource({ line_id: lineId, kind, endpoint_label: label.trim() }, lineName); setLabel(""); onAdded(c.id); }
      catch (err) { setError(err); } finally { setBusy(false); }
    }}>
      <Field label="Source type">
        <Select aria-label="Source type" value={kind} onChange={(e) => setKind(e.target.value as ConnectionKind)}>
          {KINDS.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
        </Select>
      </Field>
      <Field label="Name" hint={`${info.hint} Addresses, users and passwords go in the collector's local config, never here.`}>
        <Input aria-label="Source name" required value={label} placeholder={info.example} autoComplete="off" onChange={(e) => setLabel(e.target.value)} />
      </Field>
      <Button type="submit" variant="primary" disabled={busy || !!problem}>{busy ? "Adding" : "Add source"}</Button>
      {(problem || error != null) && (
        <div className="sm:col-span-3">{problem ? <Notice tone="danger">{problem}</Notice> : <ErrorNotice error={error} />}</div>
      )}
    </form>
  );
}

function SourceRow({ s, active, onPick, onTested }: { s: SourceView; active: boolean; onPick: () => void; onTested: () => void }) {
  const c = s.connection;
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <li className="px-4 py-3" data-testid="source-row">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-ink">{c.endpoint_label}</p>
          <p className="text-xs text-ink-muted">{kindLabel(c.kind)} · {c.mapped} signal{c.mapped === 1 ? "" : "s"} mapped</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={STATUS_TEXT[c.status].tone}>{STATUS_TEXT[c.status].label}</Badge>
          <Button size="sm" disabled={busy} onClick={async () => {
            setBusy(true); setError(null);
            try { const next = await testSource(c.id); setResult(testResult(next)); onTested(); } catch (e) { setError(e); } finally { setBusy(false); }
          }}>{busy ? "Testing" : "Test"}</Button>
          <Button size="sm" variant={active ? "primary" : "secondary"} aria-pressed={active} onClick={onPick}>{active ? "Mapping this" : "Map signals"}</Button>
        </div>
      </div>
      {result && <div className="mt-2" data-testid="test-result"><Notice tone={result.ok ? "success" : "danger"} role="status">{result.text}</Notice></div>}
      {error != null && <div className="mt-2"><ErrorNotice error={error} /></div>}
      {!SAMPLE_MODE && c.status === "draft" && c.collector_config && (
        <details className="mt-2 text-xs text-ink-muted">
          <summary className="cursor-pointer">Collector config for this source</summary>
          <pre className="mt-1 overflow-x-auto rounded-md bg-surface-sunken p-2">{c.collector_config}</pre>
        </details>
      )}
    </li>
  );
}

function Mapper({ source, machines, onSaved }: { source: SourceView; machines: Machine[]; onSaved: () => void }) {
  const c = source.connection;
  const browse = useLoad<BrowseResult>(() => browseTags(c.id, machines), [c.id, c.browsed, machines.length]);
  const initial = useMemo(() => picksFromMap(source.map), [source.map]);
  const [picks, setPicks] = useState<Picks>(initial.picks);
  const [ideal, setIdeal] = useState<IdealRates>(initial.ideal);
  const [search, setSearch] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const problems = mappingProblems({ picks, ideal, machines });
  const groups = useMemo(() => groupTags(browse.data?.items ?? [], search), [browse.data, search]);
  const addresses = Object.values(picks).flatMap((m) => Object.values(m)).filter(Boolean) as string[];
  const set = (mid: string, key: string, v: string) => { setSaved(false); setPicks((p) => ({ ...p, [mid]: { ...p[mid], [key]: v } })); };

  if (browse.error != null) return <div className="px-4 py-3"><ErrorNotice error={browse.error} /></div>;
  if (!browse.data) return <p className="px-4 py-3 text-sm text-ink-muted">Loading tags…</p>;
  if (!browse.data.items.length) {
    return <EmptyState title="No tags to pick yet" body="Press Test on the source. When the collector can browse it, its tags appear here." />;
  }
  return (
    <div>
      <div className="flex flex-wrap items-end gap-3 border-b border-line px-4 py-3">
        <Field label="Search tags" hint={`${browse.data.items.length} tags found`}>
          <Input aria-label="Search tags" type="search" value={search} placeholder="e.g. reject" onChange={(e) => setSearch(e.target.value)} />
        </Field>
        <Button onClick={() => setPicks((p) => suggestPicks(browse.data!, p))}>Fill from names</Button>
      </div>
      <ul className="divide-y divide-line">
        {machines.map((m) => (
          <li key={m.id} className="px-4 py-3" data-testid="machine-slots" data-machine={m.name}>
            <p className="text-sm font-semibold text-ink">{m.name}</p>
            <div className="mt-2 grid gap-3 sm:grid-cols-2">
              {SLOTS.map((slot) => (
                <Field key={slot.key} label={slot.label} hint={slot.hint}>
                  <Select aria-label={`${m.name} ${slot.label}`} value={picks[m.id]?.[slot.key] ?? ""} onChange={(e) => set(m.id, slot.key, e.target.value)}>
                    <option value="">Not mapped</option>
                    {groups.map((g) => (
                      <optgroup key={g.folder} label={g.folder}>
                        {g.tags.map((t) => <option key={t.address} value={t.address}>{t.label}</option>)}
                      </optgroup>
                    ))}
                    {picks[m.id]?.[slot.key] && !groups.some((g) => g.tags.some((t) => t.address === picks[m.id]?.[slot.key])) && (
                      <option value={picks[m.id]![slot.key]!}>{picks[m.id]![slot.key]}</option>
                    )}
                  </Select>
                </Field>
              ))}
              {picks[m.id]?.good && (
                <Field label="Ideal cycle time (seconds)" hint="Needed for performance">
                  <Input aria-label={`${m.name} ideal cycle time`} inputMode="decimal" value={ideal[m.id] ?? ""} onChange={(e) => { setSaved(false); setIdeal((r) => ({ ...r, [m.id]: e.target.value })); }} />
                </Field>
              )}
            </div>
          </li>
        ))}
      </ul>
      <p className="px-4 pb-2 text-xs text-ink-muted">{ALARMS_NOTE}</p>
      <PreviewPanel connectionId={c.id} addresses={addresses} />
      <div className="space-y-2 border-t border-line px-4 py-3">
        {addresses.length > 0 && problems.length > 0 && <Notice tone="danger"><ul className="list-disc pl-4">{problems.map((p) => <li key={p}>{p}</li>)}</ul></Notice>}
        {error != null && <ErrorNotice error={error} />}
        {saved && <Notice tone="success" role="status">Mapping saved. KPIs stay off until you turn the connection on.</Notice>}
        <Button variant="primary" disabled={saving || problems.length > 0} onClick={async () => {
          setSaving(true); setError(null);
          try { await saveMapping(c.id, mapBody(picks, ideal, source.map).items); setSaved(true); onSaved(); } catch (e) { setError(e); } finally { setSaving(false); }
        }}>{saving ? "Saving" : "Save mapping"}</Button>
      </div>
    </div>
  );
}

function PreviewPanel({ connectionId, addresses }: { connectionId: string; addresses: string[] }) {
  const [left, setLeft] = useState<number | null>(null);
  const [samples, setSamples] = useState<PreviewSample[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [now, setNow] = useState(() => Date.now());
  const [done, setDone] = useState(false);
  const tick = useRef(0);
  useEffect(() => {
    if (left == null) return;
    const t = setTimeout(async () => {
      tick.current += 1;
      try { setSamples(await previewTick(connectionId, addresses, tick.current)); setNow(Date.now()); } catch (e) { setError(e); }
      const next = left - PREVIEW_EVERY_SECONDS;
      if (next <= 0) { setLeft(null); setDone(true); } else setLeft(next);
    }, left === PREVIEW_SECONDS ? 0 : PREVIEW_EVERY_SECONDS * 1000);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [left, connectionId]);
  const rows = previewRows(addresses, samples, now);
  const running = left != null;
  return (
    <div className="border-t border-line px-4 py-3" data-testid="preview-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-ink">Live values</h3>
          <p className="text-xs text-ink-muted">Watch the picked tags for {PREVIEW_SECONDS} seconds before you trust them.{SAMPLE_MODE ? " Sample values from the line simulator." : ""}</p>
        </div>
        <Button disabled={running || addresses.length === 0} onClick={() => { tick.current = 0; setSamples([]); setError(null); setDone(false); setLeft(PREVIEW_SECONDS); }}>
          {running ? `Watching… ${Math.max(0, left!)} s` : `Preview ${PREVIEW_SECONDS} s`}
        </Button>
      </div>
      {error != null && <div className="mt-2"><ErrorNotice error={error} /></div>}
      {(running || done) && addresses.length > 0 && (
        <>
          <ul className="mt-2 divide-y divide-line rounded-md border border-line" aria-live="polite">
            {rows.map((r) => (
              <li key={r.address} className="flex items-center justify-between gap-2 px-3 py-2 text-sm" data-testid="preview-row" data-state={r.state}>
                <span className="min-w-0 truncate text-ink-muted">{r.address.split(/[;/]/).pop()}</span>
                <span className="tabular-nums text-ink">{r.value ?? "waiting"}{r.ageSeconds != null && <span className="ml-2 text-xs text-ink-muted">{r.ageSeconds} s ago</span>}</span>
              </li>
            ))}
          </ul>
          {done && <p className="mt-2 text-sm text-ink" data-testid="preview-summary">{previewSummary(rows)}</p>}
          {!SAMPLE_MODE && rows.some((r) => r.state === "waiting") && (
            <p className="mt-1 text-xs text-ink-muted">The collector reads a tag once it is in a saved mapping. Saving does not turn KPIs on.</p>
          )}
        </>
      )}
    </div>
  );
}

function Checklist({ machines, source }: { machines: Machine[]; source: SourceView | null }) {
  const c = useMemo(() => lineChecklist(machines, source?.map ?? []), [machines, source]);
  return (
    <Card>
      <CardHeader title="What you get from this data" subtitle="Fixed rules: each KPI needs specific tags." />
      <ul className="divide-y divide-line" data-testid="checklist">
        {c.summary.map((i) => (
          <li key={i.key} className="flex items-start gap-2 px-4 py-2 text-sm" data-state={i.state}>
            <Badge tone={i.state === "ready" ? "success" : "accent"}>{i.state === "ready" ? "Ready" : "Needs"}</Badge>
            <span className="text-ink">{i.text}</span>
          </li>
        ))}
      </ul>
      {c.rows.length > 1 && (
        <details className="border-t border-line px-4 py-2 text-sm">
          <summary className="cursor-pointer text-ink-muted">By machine</summary>
          <ul className="mt-2 space-y-1">{c.rows.map((r) => <li key={r.machine_id}><span className="font-medium text-ink">{r.machine_name}</span> <span className="text-ink-muted">{r.ready} of {r.items.length} ready</span></li>)}</ul>
        </details>
      )}
    </Card>
  );
}

function Health({ sources }: { sources: SourceView[] }) {
  const mapped = sources.filter((s) => s.health && s.connection.mapped > 0);
  return (
    <Card>
      <CardHeader title="Health" subtitle="Last value, quality and gaps for every mapped tag." actions={<Link className="text-xs text-accent-strong hover:underline" href="/settings/notifications">Connection-down notifications</Link>} />
      {mapped.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">Nothing to watch yet. Map and save tags first.</p> : (
        <ul className="divide-y divide-line" data-testid="health">
          {mapped.map((s) => (
            <li key={s.connection.id} className="px-4 py-3">
              <p className="text-sm font-medium text-ink">{s.connection.endpoint_label} <span className="font-normal text-ink-muted">· last value {ageText(s.health!.last_seen)}</span></p>
              <ul className="mt-1 space-y-1">{healthLines(s.health!).map((h) => <li key={h.text} className="text-sm"><Badge tone={h.tone}>{h.tone === "success" ? "OK" : "Check"}</Badge> <span className="text-ink">{h.text}</span></li>)}</ul>
              {s.health!.signals.length > 0 && (
                <details className="mt-1 text-xs text-ink-muted"><summary className="cursor-pointer">Every tag</summary>
                  <ul className="mt-1 space-y-0.5">{s.health!.signals.map((g) => <li key={g.address}>{g.machine_name} · {g.role.replace(/_/g, " ")}: {g.last_value ?? "no value"} ({ageText(g.last_seen)}){g.stale ? " · stopped updating" : ""}</li>)}</ul>
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function LineDataView({ lineId, lineName, machines }: { lineId: string; lineName: string; machines: Machine[] }) {
  const sources = useLoad(() => loadSources(lineId), [lineId]);
  const [activeId, setActiveId] = useState<string | null>(null);
  if (sources.error != null) return <ErrorNotice error={sources.error} />;
  if (!sources.data) return <p className="text-sm text-ink-muted">Loading the line&apos;s data sources…</p>;
  const list = sources.data;
  const active = list.find((s) => s.connection.id === activeId) ?? list[0] ?? null;
  return (
    <div className="space-y-4">
      <Notice tone="info"><span className="mr-2 inline-block align-middle"><ReadOnlyBadge /></span>{READ_ONLY_TEXT}</Notice>
      <Card>
        <CardHeader title="Sources" subtitle="OPC UA, MQTT, SQL, historian or a watched folder for this line." />
        {list.length > 0 && <ul className="divide-y divide-line">{list.map((s) => (
          <SourceRow key={s.connection.id} s={s} active={active?.connection.id === s.connection.id} onPick={() => setActiveId(s.connection.id)} onTested={sources.reload} />
        ))}</ul>}
        <div className={list.length ? "border-t border-line" : ""}>
          <AddSource lineId={lineId} lineName={lineName} onAdded={(id) => { setActiveId(id); sources.reload(); }} />
        </div>
      </Card>
      {active && machines.length === 0 && <Notice tone="accent">Add machines to this line first (Equipment), then map their tags here.</Notice>}
      {active && machines.length > 0 && (
        <Card>
          <CardHeader title={`Map signals · ${active.connection.endpoint_label}`} subtitle="Pick a tag for each machine. Search the tag list, then check the live values." />
          <Mapper key={active.connection.id} source={active} machines={machines} onSaved={sources.reload} />
        </Card>
      )}
      <Checklist machines={machines} source={active} />
      <Health sources={list} />
    </div>
  );
}
