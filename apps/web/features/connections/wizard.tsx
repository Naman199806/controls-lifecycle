"use client";
/**
 * Connect wizard for one line (brief 113): source → install and test the collector → map each machine's signals
 * (suggested from names; a person confirms) → preview 10 minutes of events → turn on. Then the health panel:
 * last value per signal, stale signals, gaps, clock drift, "connection down".
 */
import Link from "next/link";
import { useEffect, useState } from "react";
import { useApiKeysT } from "@/lib/i18n/apikeys";
import { useConnectT } from "@/lib/i18n/connect";
import { minutesText, ratioText } from "@/features/metric-source/format";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Input, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { listMachines } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { API_CONFIGURED } from "@/lib/api";
import {
  getBrowse, getConnection, getHealth, getMap, getPreview, listEvents, saveMap, setAutoIncident, setConnectionOn,
  simulateCollectorTest,
} from "./api";
import { ClockPanel } from "../source-clock/clock-panel";
import { READ_ONLY } from "./connections-view";
import { CountersPanel } from "./counters";
import { ProgramMapping } from "./program-mapping";
import { SignalApproval } from "./signal-approval";
import { SourceIdentityCard } from "./source-identity";
import { WaitingNodes } from "./waiting-nodes";
import {
  HEALTH_TEXT, ROLES, STATE_TEXT, STEPS, agoText, applyPatterns, currentStep, diagnosticBundle, diagnosticFilename, draftRows,
  filterRows, kindLabel, mapBody, mapProblems, roleLabel, setupCommand, staleReason, statusBadge, timeline, type MapRow,
} from "./logic";
import type { ConnEvent, Connection, Health, Preview, SignalRole } from "./types";
import { MachineTestLink } from "@/features/machine-test/link";
import { RawKeptNote } from "../raw-kept/lazy";

function Steps({ at, reached, done, onPick }: { at: number; reached: number; done: boolean; onPick: (i: number) => void }) {
  return (
    <ol className="flex flex-wrap gap-2" aria-label="Steps">
      {STEPS.map((s, i) => (
        <li key={s}>
          <button type="button" disabled={i > reached} onClick={() => onPick(i)} aria-current={i === at ? "step" : undefined}
            className={cx("flex min-h-10 items-center gap-2 rounded-md border px-3 text-sm",
              i === at ? "border-accent bg-accent-soft font-semibold text-ink" : i <= reached ? "border-line text-ink-muted hover:bg-surface-sunken" : "border-line text-ink-faint")}>
            <span className="tabular-nums">{i < reached || (done && i === reached) ? "✓" : i + 1}</span>{s}
          </button>
        </li>
      ))}
    </ol>
  );
}

function CopyConfig({ value, label = "Copy config" }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button size="sm" variant="secondary" onClick={async () => {
      try { await navigator.clipboard.writeText(value); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* the text is selectable */ }
    }}>{copied ? "Copied" : label}</Button>
  );
}

function InstallStep({ c, onTested }: { c: Connection; onTested: () => void }) {
  const [busy, setBusy] = useState(false);
  const { t: keys } = useApiKeysT();
  useEffect(() => {
    if (!API_CONFIGURED || c.status !== "draft") return;
    const t = setInterval(onTested, 4000);                  // the collector reports the test result itself
    return () => clearInterval(t);
  }, [c.status, onTested]);
  return (
    <Card>
      <CardHeader title="Set it up on the plant PC" subtitle="On a PC or VM on the plant network that can reach the source" />
      <div className="space-y-3 px-4 py-3 text-sm">
        <Link className="inline-flex min-h-10 items-center text-accent underline" href={`/settings/api-keys?line=${c.line_id}`}>{keys("apikeys.line_link")}</Link>
        <ol className="list-decimal space-y-1 pl-5 text-ink-muted">
          <li>Install the collector there, once (the plant IT guide is <span className="font-mono">docs/pilot/collector-install.md</span>).</li>
          <li>Open PowerShell as administrator and run the command below. It asks for the address and the password; both stay on that PC.</li>
          <li>The collector service tests the connection by itself. The result shows up here within a minute.</li>
        </ol>
        <pre className="overflow-x-auto rounded-md border border-line bg-surface-sunken p-3 font-mono text-xs text-ink">{setupCommand(c.id)}</pre>
        <CopyConfig value={setupCommand(c.id)} label="Copy command" />
        <details>
          <summary className="min-h-10 cursor-pointer py-2 text-ink-muted">Running it by hand instead (Docker or Python)</summary>
          <p className="mb-2 text-ink-muted">Save this as <span className="font-mono">line.toml</span>, set each <span className="font-mono">*_env</span> variable on that host, then run <span className="font-mono">python -m collector.mapping test --config line.toml</span>.</p>
          <div className="relative">
            <pre className="overflow-x-auto rounded-md border border-line bg-surface-sunken p-3 font-mono text-xs text-ink">{c.collector_config}</pre>
            <div className="absolute right-2 top-2"><CopyConfig value={c.collector_config} /></div>
          </div>
        </details>
        {c.status === "draft" ? (
          <div className="flex flex-wrap items-center gap-3">
            <Badge tone="neutral">{c.health.collector === "waiting" ? statusBadge(c).label : <>Waiting for the collector&apos;s test</>}</Badge>
            {!API_CONFIGURED && <Button disabled={busy} onClick={async () => { setBusy(true); await simulateCollectorTest(c.id); onTested(); }}>Simulate the collector test</Button>}
          </div>
        ) : <Notice tone="success">Connection tested: the collector browsed {c.browsed} tags, topics or columns ({agoText(c.last_seen)}).</Notice>}
      </div>
    </Card>
  );
}

function MapStep({ c, onSaved, onTurnedOn }: { c: Connection; onSaved: () => void; onTurnedOn: () => void }) {
  const { t } = useConnectT();
  const [byHand, setByHand] = useState(false);
  const machines = useLoad(() => listMachines(c.line_id), [c.line_id]);
  const data = useLoad(async () => {
    const ms = machines.data?.map((m) => ({ id: m.id, name: m.name })) ?? [];
    const [b, saved] = await Promise.all([getBrowse(c.id, ms), getMap(c.id)]);
    return { b, saved };
  }, [c.id, machines.data?.length ?? -1]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <ListSkeleton rows={5} label="Loading signals" />;
  const ms = data.data.b.machines.length ? data.data.b.machines : (machines.data ?? []).map((m) => ({ id: m.id, name: m.name }));
  return (
    <div className="space-y-4">
      <SignalApproval lineId={c.line_id} onTurnedOn={onTurnedOn} />
      <ProgramMapping c={c} machines={ms} onSaved={onSaved} />
      <details onToggle={(e) => { const open = e.currentTarget.open; setByHand(open); if (open) data.reload(); }}>
        <summary className="min-h-11 cursor-pointer py-3 text-sm text-ink-muted">{t("signals.by_table")}</summary>
        {byHand && <MapEditor key={`${c.id}-${ms.length}-${data.data.saved.length}`} c={c} machines={ms} initial={draftRows(data.data.b, data.data.saved)} onSaved={onSaved} />}
      </details>
    </div>
  );
}

function MapEditor({ c, machines: ms, initial, onSaved }: {
  c: Connection; machines: { id: string; name: string }[]; initial: MapRow[]; onSaved: () => void;
}) {
  const [rows, setRows] = useState<MapRow[]>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [q, setQ] = useState("");
  const [pattern, setPattern] = useState("");
  const [patternRole, setPatternRole] = useState<SignalRole>("run_state");
  const [bulkNote, setBulkNote] = useState<{ tone: "success" | "accent"; text: string } | null>(null);
  const problems = mapProblems(rows);
  const set = (i: number, patch: Partial<MapRow>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const shown = filterRows(rows, q);
  const trial = pattern.trim() ? applyPatterns(rows, [{ pattern, role: patternRole }], ms, "") : null;
  const applyPattern = () => {
    if (!trial) return;
    setRows(trial.rows);
    setBulkNote(trial.matched ? { tone: trial.problems.length ? "accent" : "success", text: `${trial.matched} signals mapped as ${roleLabel(patternRole).toLowerCase()}. Check the rows, then save.${trial.problems.length ? " " + trial.problems.join(" ") : ""}` }
      : { tone: "accent", text: trial.problems[0] ?? "No signal matches that pattern." });
  };
  return (
    <Card>
      <CardHeader title="Map each machine's signals" subtitle="Suggested from names. Tick each row you confirm; only ticked rows are used." />
      {rows.length > 0 && (
        <div className="space-y-2 border-b border-line px-4 py-3">
          <div className="grid gap-2 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)_auto]">
            <Input aria-label="Search signals" className="h-10" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${rows.length} signals`} />
            <span className="hidden self-center text-xs text-ink-muted md:block">or map by name</span>
            <Input aria-label="Name pattern" className="h-10 font-mono" value={pattern} onChange={(e) => { setPattern(e.target.value); setBulkNote(null); }} placeholder="**/State   (* one folder, ** any depth)" />
            <div className="flex gap-2">
              <Select aria-label="Role for the pattern" className="h-10" value={patternRole} onChange={(e) => setPatternRole(e.target.value as SignalRole)}>
                {ROLES.map((x) => <option key={x.role} value={x.role}>{x.label}</option>)}
              </Select>
              <Button disabled={!trial || trial.matched === 0} onClick={applyPattern}>{trial ? `Map ${trial.matched}` : "Map"}</Button>
            </div>
          </div>
          {trial && trial.matched === 0 && <p className="text-xs text-ink-muted">{trial.problems[0] ?? "No signal matches that pattern yet."}</p>}
          {bulkNote && <Notice tone={bulkNote.tone}>{bulkNote.text}</Notice>}
          {q && <p className="text-xs text-ink-muted" aria-live="polite">{shown.length} of {rows.length} shown</p>}
        </div>
      )}
      {rows.length === 0 ? <EmptyState title="Nothing browsed yet" body="Run the collector's test so it can list tags, topics or columns." /> : (
        <>
        <ul className="divide-y divide-line md:hidden">
          {shown.map((r) => { const i = rows.indexOf(r); return (
            <li key={r.address} className="space-y-2 px-4 py-3">
              <label className="flex min-h-10 items-start gap-3">
                <input type="checkbox" className="mt-0.5 h-5 w-5 accent-accent" checked={r.confirmed} onChange={(e) => set(i, { confirmed: e.target.checked })} />
                <span className="min-w-0"><span className="block font-medium text-ink">{r.name}</span><span className="block break-all font-mono text-xs text-ink-faint">{r.address}</span>
                  {r.why ? <span className="mt-1 block text-xs text-ink-muted">Suggested: {r.why}</span> : null}</span>
              </label>
              <div className="grid grid-cols-2 gap-2">
                <Select aria-label={`Machine for ${r.name}`} className="h-10" value={r.machine_id} onChange={(e) => set(i, { machine_id: e.target.value })}>
                  <option value="">Not mapped</option>{ms.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                </Select>
                <Select aria-label={`Role of ${r.name}`} className="h-10" value={r.role} onChange={(e) => set(i, { role: e.target.value as MapRow["role"] })}>
                  <option value="">No role</option>{ROLES.map((x) => <option key={x.role} value={x.role}>{x.label}</option>)}
                </Select>
                {r.role === "good_count" && <Input aria-label={`Ideal cycle time for ${r.name}`} className="col-span-2 h-10" inputMode="decimal" value={r.ideal_cycle_seconds} onChange={(e) => set(i, { ideal_cycle_seconds: e.target.value })} placeholder="Ideal cycle time, seconds" />}
              </div>
            </li>
          ); })}
        </ul>
        <div className="hidden overflow-x-auto md:block">
          <Table>
            <thead><tr><Th>Use</Th><Th>Signal</Th><Th>Machine</Th><Th>Role</Th><Th>Ideal cycle (s)</Th><Th>Why suggested</Th></tr></thead>
            <tbody>
              {shown.map((r) => { const i = rows.indexOf(r); return (
                <tr key={r.address} className={r.confirmed ? "" : "text-ink-muted"}>
                  <Td><input type="checkbox" className="h-5 w-5 accent-accent" aria-label={`Use ${r.name}`} checked={r.confirmed} onChange={(e) => set(i, { confirmed: e.target.checked })} /></Td>
                  <Td><span className="block font-medium text-ink">{r.name}</span><span className="block font-mono text-xs text-ink-faint">{r.address}</span></Td>
                  <Td><Select aria-label={`Machine for ${r.name}`} className="h-10 min-w-40" value={r.machine_id} onChange={(e) => set(i, { machine_id: e.target.value })}>
                    <option value="">Not mapped</option>{ms.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                  </Select></Td>
                  <Td><Select aria-label={`Role of ${r.name}`} className="h-10 min-w-36" value={r.role} onChange={(e) => set(i, { role: e.target.value as MapRow["role"] })}>
                    <option value="">No role</option>{ROLES.map((x) => <option key={x.role} value={x.role}>{x.label}</option>)}
                  </Select></Td>
                  <Td>{r.role === "good_count" ? <Input aria-label={`Ideal cycle time for ${r.name}`} className="h-10 w-24" inputMode="decimal" value={r.ideal_cycle_seconds} onChange={(e) => set(i, { ideal_cycle_seconds: e.target.value })} placeholder="2.0" /> : <span className="text-ink-faint">-</span>}</Td>
                  <Td className="text-xs">{r.why ? <Badge tone="info">Name match · needs your tick</Badge> : r.confirmed ? <Badge tone="success">Confirmed</Badge> : ""}{r.why && <span className="mt-1 block text-ink-faint">{r.why}</span>}</Td>
                </tr>
              ); })}
            </tbody>
          </Table>
        </div>
        </>
      )}
      <div className="space-y-2 border-t border-line px-4 py-3">
        {problems.length > 0 && rows.some((r) => r.confirmed) && <Notice tone="accent">{problems.join(" ")}</Notice>}
        {error != null && <ErrorNotice error={error} />}
        <div className="flex justify-end">
          <Button variant="primary" disabled={busy || problems.length > 0} onClick={async () => {
            setBusy(true); setError(null);
            try { await saveMap(c.id, mapBody(rows).items); onSaved(); } catch (e) { setError(e); } finally { setBusy(false); }
          }}>{busy ? "Saving" : `Save ${rows.filter((r) => r.confirmed).length} signals`}</Button>
        </div>
      </div>
    </Card>
  );
}

function Timeline({ p }: { p: Preview }) {
  const segs = timeline(p.events, p.start, p.end);
  return (
    <div className="space-y-3">
      {p.machines.map((m) => (
        <div key={m.machine_id}>
          <p className="mb-1 text-xs font-medium text-ink">{m.machine_name}</p>
          <div className="relative h-6 overflow-hidden rounded bg-surface-sunken" role="img" aria-label={`State timeline for ${m.machine_name}`}>
            {(segs.get(m.machine_id) ?? []).map((s, i) => (
              <span key={i} className={cx("absolute inset-y-0", STATE_TEXT[s.state]?.bar)} style={{ left: `${s.left}%`, width: `${s.width}%` }} title={STATE_TEXT[s.state]?.label} />
            ))}
          </div>
        </div>
      ))}
      <p className="flex flex-wrap gap-3 text-xs text-ink-muted">{Object.values(STATE_TEXT).map((s) => <span key={s.label} className="flex items-center gap-1"><span className={cx("inline-block h-2.5 w-2.5 rounded-sm", s.bar)} />{s.glyph} {s.label}</span>)}</p>
    </div>
  );
}

function PreviewStep({ c, onNext }: { c: Connection; onNext: () => void }) {
  const p = useLoad(() => getPreview(c.id, 5), [c.id]);
  if (p.error != null) return <ErrorNotice error={p.error} />;
  if (!p.data) return <ListSkeleton rows={5} label="Building the preview" />;
  const m = p.data.machines[0];
  return (
    <Card>
      <CardHeader title="Preview the last 5 minutes" subtitle={`${p.data.signals} values read · nothing is saved until you turn the connection on`} actions={<Button onClick={p.reload}>Refresh</Button>} />
      <div className="space-y-4 px-4 py-3">
        {m ? (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="OEE" value={ratioText(m.oee)} hint={`A ${ratioText(m.availability)} · P ${ratioText(m.performance)} · Q ${ratioText(m.quality)}`} />
            <Stat label="Unplanned downtime" value={minutesText(m.downtime_minutes)} hint={`${m.failures} stops`} tone={m.downtime_minutes > 0 ? "danger" : undefined} />
            <Stat label="Good / reject" value={`${m.good} / ${m.reject}`} />
            <Stat label="MTBF / MTTR" value={`${minutesText(m.mtbf_minutes)} / ${minutesText(m.mttr_minutes)}`} />
          </div>
        ) : <Notice tone="accent">No mapped values arrived in the last 5 minutes. Check the collector is running.</Notice>}
        <Timeline p={p.data} />
        <div className="overflow-x-auto">
          <Table>
            <thead><tr><Th>State</Th><Th>From</Th><Th>Minutes</Th><Th>Reason</Th><Th>Raw signal</Th></tr></thead>
            <tbody>{p.data.events.map((e, i) => (
              <tr key={i}>
                <Td>{STATE_TEXT[e.state]?.glyph} {STATE_TEXT[e.state]?.label}{e.planned && <Badge tone="neutral">Planned</Badge>}</Td>
                <Td className="tabular-nums">{new Date(e.start).toLocaleTimeString()}</Td>
                <Td className="tabular-nums">{e.minutes}</Td>
                <Td>{e.reason_code ? <><span className="font-mono">{e.reason_code}</span>{e.reason_text ? ` · ${e.reason_text}` : ""}</> : e.reason_text ?? ""}</Td>
                <Td className="max-w-56 truncate font-mono text-xs text-ink-faint" title={e.refs.join("\n")}>{e.refs[0]}</Td>
              </tr>
            ))}</tbody>
          </Table>
        </div>
        {p.data.warnings.map((w) => <Notice key={w} tone="accent">{w}</Notice>)}
        <p className="text-xs text-ink-muted">Rule: {p.data.source}</p>
        <div className="flex justify-end"><Button variant="primary" onClick={onNext}>Looks right, continue</Button></div>
      </div>
    </Card>
  );
}

function DiagnosticButton({ c, health, events }: { c: Connection; health: NonNullable<ReturnType<typeof useLoad<Health>>["data"]>; events: ConnEvent[] }) {
  const download = () => {
    const blob = new Blob([JSON.stringify(diagnosticBundle(c, health, events), null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = diagnosticFilename(c); a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-md border border-line px-3 py-2">
      <Button variant="secondary" onClick={download}>Download diagnostic file</Button>
      <p className="min-w-0 flex-1 text-xs text-ink-muted">Send this to us when something looks wrong. It holds each signal&apos;s last value, age and reason, and recent events. Passwords, keys and tokens are removed, and you can open it in any text editor first.</p>
    </div>
  );
}

function HealthPanel({ c }: { c: Connection }) {
  const h = useLoad(() => getHealth(c.id), [c.id, c.status]);
  const ev = useLoad(() => listEvents(c.id), [c.id, c.status]);
  if (h.error != null) return <ErrorNotice error={h.error} />;
  if (!h.data) return <ListSkeleton rows={3} label="Loading health" />;
  const ht = HEALTH_TEXT[h.data.status];
  return (
    <Card>
      <CardHeader title="Health" subtitle="Last value seen, stale signals, gaps and clock drift" actions={<Badge tone={ht.tone}>{ht.label}</Badge>} />
      <div className="px-4 pt-3 empty:hidden"><RawKeptNote lineId={c.line_id ?? undefined} connectionId={c.id} /></div>
      <div className="space-y-3 px-4 py-3">
        {h.data.alert && <Notice tone="danger" role="alert">{h.data.alert}</Notice>}
        {h.data.warnings.map((w) => <Notice key={w} tone="accent">{w}</Notice>)}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Last value" value={agoText(h.data.last_seen)} />
          <Stat label="Stale signals" value={h.data.stale.length} tone={h.data.stale.length ? "danger" : undefined} />
          <Stat label="Clock drift" value={h.data.clock_drift_seconds == null ? "n/a" : `${h.data.clock_drift_seconds} s`} />
          <Stat label="Waiting to send" value={h.data.buffered ?? 0} hint="Kept on the collector while offline" />
        </div>
        {h.data.signals.length > 0 && (
          <div className="overflow-x-auto">
            <Table>
              <thead><tr><Th>Signal</Th><Th>Machine</Th><Th>Role</Th><Th>Last value</Th><Th>Seen</Th><Th>Why it is stale</Th></tr></thead>
              <tbody>{h.data.signals.map((s) => { const why = staleReason(s, h.data!); return (
                <tr key={s.address}>
                  <Td className="font-mono text-xs">{s.address}</Td><Td>{s.machine_name}</Td><Td>{roleLabel(s.role)}</Td>
                  <Td className="font-mono tabular-nums">{s.last_value ?? "-"}</Td>
                  <Td>{s.stale ? <Badge tone="danger">Stale · {agoText(s.last_seen)}</Badge> : agoText(s.last_seen)}</Td>
                  <Td className="max-w-80 text-xs">{why ? <><span className="block text-ink">{why.text}</span><span className="block text-ink-muted">{why.fix}</span></> : <span className="text-ink-faint">-</span>}</Td>
                </tr>
              ); })}</tbody>
            </Table>
          </div>
        )}
        <DiagnosticButton c={c} health={h.data} events={ev.data ?? []} />
        {ev.data && ev.data.length > 0 && (
          <details className="text-sm"><summary className="min-h-10 cursor-pointer py-2 text-ink-muted">Health log ({ev.data.length})</summary>
            <ul className="space-y-1 text-xs text-ink-muted">{ev.data.slice(0, 20).map((e, i) => <li key={i}><span className="tabular-nums">{new Date(e.at).toLocaleString()}</span> · {e.kind}</li>)}</ul>
          </details>
        )}
      </div>
    </Card>
  );
}

function TurnOnStep({ c, onChanged }: { c: Connection; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const on = c.status === "on";
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title={on ? "The connection is on" : "Turn the connection on"} subtitle={on ? "OEE, downtime by reason and MTBF / MTTR now come from this line's signals." : "KPI rows are built from the values already read, then from every new value."} />
        <div className="space-y-3 px-4 py-3 text-sm">
          <div className="flex flex-wrap gap-2">
            <Button variant={on ? "secondary" : "primary"} disabled={busy} onClick={async () => {
              setBusy(true); setError(null);
              try { await setConnectionOn(c.id, !on); onChanged(); } catch (e) { setError(e); } finally { setBusy(false); }
            }}>{on ? "Turn off" : "Turn on"}</Button>
            <Link className="inline-flex min-h-10 items-center text-accent-strong hover:underline" href={`/lines/${encodeURIComponent(c.line_id)}/kpis`}>Open the line&apos;s Losses &amp; KPIs</Link>
          </div>
          <label className="flex min-h-10 items-start gap-2 rounded-md border border-line px-3 py-2">
            <input type="checkbox" className="mt-1 h-5 w-5 accent-accent" checked={c.automation.open_incident_on_fault} disabled={busy}
              onChange={async (e) => { setBusy(true); try { await setAutoIncident(c.id, e.target.checked); onChanged(); } catch (err) { setError(err); } finally { setBusy(false); } }} />
            <span><span className="block font-medium text-ink">Open an incident when a machine faults</span>
              <span className="block text-xs text-ink-muted">Off by default. The incident gets the fault code, and troubleshooting opens with it filled in. Nothing is sent to the machine.</span></span>
          </label>
          {error != null && <ErrorNotice error={error} />}
        </div>
      </Card>
      <ClockPanel lineId={c.line_id} connectionId={c.id} />
      <CountersPanel connectionId={c.id} />
      <HealthPanel c={c} />
    </div>
  );
}

export function ConnectionWizard({ id }: { id: string }) {
  const conn = useLoad(() => getConnection(id), [id]);
  const [picked, setStep] = useState<number | null>(null);
  const c = conn.data;
  const reached = c ? currentStep(c) : 0;
  if (conn.error != null) return <ErrorNotice error={conn.error} />;
  if (!c) return <ListSkeleton rows={6} label="Loading connection" />;
  const step = picked ?? reached;
  const advance = (to: number) => { conn.reload(); setStep(to); };
  return (
    <div className="space-y-4">
      <div>
        <p className="text-sm text-ink-muted"><Link className="text-accent-strong hover:underline" href="/settings/integrations/connections">Live connections</Link> › {c.line_name}</p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold text-ink">{c.endpoint_label}</h2>
          <Badge tone="neutral">{kindLabel(c.kind)}</Badge>
          <Badge tone={statusBadge(c).tone}>{statusBadge(c).label}</Badge>
          {c.last_seen && <MachineTestLink connectionId={c.id} />}
        </div>
      </div>
      <Steps at={step} reached={reached} done={c.status === "on"} onPick={setStep} />
      <WaitingNodes c={c} />
      {c.status !== "draft" && <SourceIdentityCard connectionId={c.id} />}
      {step === 0 && (
        <Card><CardHeader title="Source" subtitle={READ_ONLY} />
          <dl className="grid gap-2 px-4 py-3 text-sm sm:grid-cols-3">
            <div><dt className="text-xs text-ink-muted">Line</dt><dd className="text-ink">{c.line_name}</dd></div>
            <div><dt className="text-xs text-ink-muted">Source</dt><dd className="text-ink">{kindLabel(c.kind)}</dd></div>
            <div><dt className="text-xs text-ink-muted">Endpoint name</dt><dd className="text-ink">{c.endpoint_label}</dd></div>
          </dl>
          <div className="flex justify-end border-t border-line px-4 py-3"><Button variant="primary" onClick={() => setStep(1)}>Continue</Button></div>
        </Card>
      )}
      {step === 1 && <InstallStep c={c} onTested={() => { conn.reload(); }} />}
      {step === 1 && c.status !== "draft" && <div className="flex justify-end"><Button variant="primary" onClick={() => setStep(2)}>Map signals</Button></div>}
      {step === 2 && <MapStep c={c} onSaved={() => advance(3)} onTurnedOn={() => advance(4)} />}
      {step === 3 && <PreviewStep c={c} onNext={() => setStep(4)} />}
      {step === 4 && <TurnOnStep c={c} onChanged={conn.reload} />}
    </div>
  );
}
