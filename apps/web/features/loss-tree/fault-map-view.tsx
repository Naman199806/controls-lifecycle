"use client";
/** The fault-code map (brief 213): PLC fault code -> reason, unmapped faults by minutes, CSV import and 197 machine-record codes. */
import { useT } from "@/lib/i18n/use-locale";
import { useState } from "react";
import { Badge, Button, Card, CardHeader, EmptyState, Select } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { loss } from "./api";
import { errText, PreviewTable, ProposeFields } from "./bits";
import { ErrorLine } from "./error-line";
import { minutesText } from "@/features/metric-source/format";
import { BIG_LOSS_LABEL, MAP_CSV_EXAMPLE } from "./logic";
import type { MapCsv, MapOp, Overview, Preview } from "./types";

export function FaultMapView({ plantId, overview, reload }: { plantId: string; overview: Overview; reload: () => void }) {
  const live = overview.tree.live;
  const reasons = overview.tree.reasons;
  const { t } = useT();
  const data = useLoad(async () => ({ un: await loss.unmapped(plantId), map: await loss.faultMap(plantId), cands: await loss.candidates(plantId) }), [plantId, overview.tree.version, overview.map_lines]);
  const [pick, setPick] = useState<Record<string, string>>({});
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [csv, setCsv] = useState("");
  const [csvRes, setCsvRes] = useState<MapCsv | null>(null);
  const [pending, setPending] = useState<{ ops: MapOp[]; label: string } | null>(null);
  const [title, setTitle] = useState("");
  const [why, setWhy] = useState("");
  const [pv, setPv] = useState<Preview | null>(null);

  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={5} label="Loading the fault map" />;
  if (!overview.tree.exists) return <EmptyState title="Make the loss tree first" body="Fault codes map to the reasons of the plant's loss tree. Start it on the Loss tree tab." />;
  const { un, map, cands } = data.data;

  /** Before go-live a line is saved at once; after, it becomes a change request with the before/after numbers. */
  async function apply(ops: MapOp[], label: string, source: "manual" | "csv" | "record" = "manual") {
    setErr(""); setMsg("");
    if (live) { setPending({ ops, label }); setTitle(label); setPv(null); return; }
    try { await loss.saveMap(plantId, ops, source); setMsg(`${label}: saved.`); setCsvRes(null); reload(); data.reload(); } catch (e) { setErr(errText(e)); }
  }
  const opFor = (code: string, machine_id: string | null, model: string | null, reason: string): MapOp => ({ code, reason_id: reason, machine_id: machine_id ?? null, model: machine_id ? null : model });

  return (
    <div className="space-y-4" data-testid="fault-map">
      {live && <p role="note" className="rounded-md border border-info/40 bg-info-soft px-3 py-2 text-sm text-ink">This plant is live: a change to the map goes to Production and Quality to approve, with the before and after numbers.</p>}
      {pending && (
        <Card data-testid="map-change"><div className="space-y-3 p-4">
          <p className="text-sm text-ink">{pending.ops.length} line{pending.ops.length === 1 ? "" : "s"} to change.</p>
          <ProposeFields title={title} setTitle={setTitle} why={why} setWhy={setWhy} />
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => { setErr(""); loss.preview(plantId, "fault_map", { ops: pending.ops }).then(setPv, (e) => setErr(errText(e))); }}>Show before and after</Button>
            <Button variant="primary" disabled={!title.trim() || !why.trim()} onClick={async () => { try { await loss.propose(plantId, { target: "fault_map", proposed: { ops: pending.ops }, title, reason: why, submit: true }); setMsg("Sent to Production and Quality for approval. See Changes."); setPending(null); setPv(null); setWhy(""); reload(); } catch (e) { setErr(errText(e)); } }}>Send for approval</Button>
            <Button variant="ghost" onClick={() => { setPending(null); setPv(null); }}>Cancel</Button>
          </div>
          {pv && <PreviewTable pv={pv} />}
        </div></Card>)}
      {err && <ErrorLine text={err} />}{msg && <p role="status" className="text-sm text-success">{msg}</p>}

      <Card>
        <CardHeader title="Faults with no reason yet" subtitle={`Biggest first, from the last ${un.days} days. Map the top few and most stops get a suggested reason without typing.`} />
        <div className="space-y-1 px-4 pb-2 text-sm text-ink-muted" data-testid="unmapped-total">
          <p>{t("downtime.view_of_log")}{un.stop_log_minutes != null ? ` ${t("downtime.view_total", { total: minutesText(un.stop_log_minutes) })}` : ""}</p>
          {(un.work_order_lines?.length ?? 0) > 0 && <p>{t("downtime.view_lines_orders", { lines: un.work_order_lines!.join(", ") })}</p>}
        </div>
        {un.items.length === 0 ? <p className="px-4 pb-4 text-sm text-ink-muted" data-testid="unmapped-empty">Every fault code with stop time has a reason. Nothing to map.</p> : (
          <div className="overflow-x-auto px-4 pb-3">
            <table className="w-full min-w-[44rem] text-left text-sm" aria-label="Unmapped fault codes">
              <thead><tr className="border-b border-line text-xs text-ink-muted"><th className="py-2 pr-3 font-medium">Fault</th><th className="py-2 pr-3 font-medium">Machine</th><th className="py-2 pr-3 text-right font-medium">Lost time</th><th className="py-2 pr-3 font-medium">Reason</th><th className="py-2" /></tr></thead>
              <tbody>{un.items.map((i) => {
                const k = `${i.machine_id}|${i.code_key}`;
                return (
                  <tr key={k} className="border-b border-line align-top last:border-0" data-testid="unmapped-row" data-code={i.code}>
                    <td className="py-2 pr-3"><span className="font-mono text-ink">{i.code}</span>{i.meaning && <span className="block text-xs text-ink-muted">{i.meaning}</span>}</td>
                    <td className="py-2 pr-3 text-ink">{i.machine_name ?? "—"}</td>
                    <td className="py-2 pr-3 text-right tabular-nums text-ink">{minutesText(i.minutes)}<span className="block text-xs text-ink-faint">{i.stops} stop{i.stops === 1 ? "" : "s"} · {Math.round(i.cumulative_share * 100)}% so far</span></td>
                    <td className="py-2 pr-3"><Select aria-label={`Reason for ${i.code}`} value={pick[k] ?? ""} onChange={(e) => setPick({ ...pick, [k]: e.target.value })} className="h-9 w-64 max-w-full"><option value="">Choose a reason…</option>{reasons.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</Select></td>
                    <td className="py-2"><Button size="sm" variant="primary" disabled={!pick[k]} onClick={() => void apply([opFor(i.code, i.machine_id ?? null, i.model ?? null, pick[k])], `Map ${i.code}`)}>Map</Button></td>
                  </tr>);
              })}</tbody>
            </table>
          </div>)}
      </Card>

      {cands.length > 0 && (
        <Card>
          <CardHeader title="Fault codes on the machine records" subtitle="From the manuals and notes kept on each machine (brief 197): not mapped yet." />
          <ul className="divide-y divide-line px-4 pb-2" aria-label="Machine record fault codes">
            {cands.map((c) => {
              const k = `rec|${c.machine_id}|${c.code_key}`;
              return (
                <li key={k} className="flex flex-wrap items-center gap-2 py-2" data-testid="candidate-row" data-code={c.code}>
                  <span className="w-16 font-mono text-sm text-ink">{c.code}</span><span className="min-w-40 flex-1 text-sm text-ink-muted">{c.machine_name}: {c.meaning ?? "no meaning noted"}</span>
                  <Select aria-label={`Reason for ${c.code} on ${c.machine_name}`} value={pick[k] ?? ""} onChange={(e) => setPick({ ...pick, [k]: e.target.value })} className="h-9 w-56 max-w-full"><option value="">Choose a reason…</option>{reasons.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</Select>
                  <Button size="sm" disabled={!pick[k]} onClick={() => void apply([opFor(c.code, c.machine_id, c.model ?? null, pick[k])], `Map ${c.code}`, "record")}>Map</Button>
                </li>);
            })}
          </ul>
        </Card>)}

      <Card>
        <CardHeader title="Mapped faults" subtitle="A machine's own line wins over its model's. Codes compare without case or leading zeros (F021 is F21)." />
        {map.length === 0 ? <p className="px-4 pb-4 text-sm text-ink-muted">No fault codes mapped yet.</p> : (
          <div className="overflow-x-auto px-4 pb-3">
            <table className="w-full min-w-[40rem] text-left text-sm" aria-label="Fault code map">
              <thead><tr className="border-b border-line text-xs text-ink-muted"><th className="py-2 pr-3 font-medium">Fault</th><th className="py-2 pr-3 font-medium">Applies to</th><th className="py-2 pr-3 font-medium">Reason</th><th className="py-2 pr-3 font-medium">Big loss</th><th className="py-2" /></tr></thead>
              <tbody>{map.map((m) => (
                <tr key={`${m.machine_id}|${m.model}|${m.code_key}`} className="border-b border-line last:border-0" data-testid="map-row" data-code={m.code}>
                  <td className="py-2 pr-3 font-mono text-ink">{m.code}</td>
                  <td className="py-2 pr-3 text-ink">{m.machine_name ?? <><Badge>Model</Badge> {m.model_label}</>}</td>
                  <td className="py-2 pr-3 text-ink">{m.reason_label ?? "Reason no longer in the tree"}</td>
                  <td className="py-2 pr-3 text-ink-muted">{m.big_loss ? BIG_LOSS_LABEL[m.big_loss] : "—"}</td>
                  <td className="py-2"><Button size="sm" variant="ghost" aria-label={`Remove ${m.code}`} onClick={() => void apply([{ code: m.code, reason_id: null, machine_id: m.machine_id ?? null, model: m.model_label ?? null }], `Remove ${m.code}`)}>Remove</Button></td>
                </tr>))}</tbody>
            </table>
          </div>)}
      </Card>

      <Card>
        <CardHeader title="Import a fault map" subtitle="CSV with code, reason (its full path in the tree) and machine or model. Check first, then save the lines that fit." />
        <div className="space-y-2 px-4 pb-4">
          <textarea aria-label="Fault map CSV" value={csv} onChange={(e) => { setCsv(e.target.value); setCsvRes(null); }} rows={4} placeholder={MAP_CSV_EXAMPLE} className="w-full rounded-md border border-line-strong bg-surface p-2 font-mono text-xs text-ink focus:border-accent focus:outline-none" />
          <div className="flex flex-wrap gap-2">
            <Button disabled={!csv.trim()} onClick={() => { setErr(""); loss.importMap(plantId, csv, false).then(setCsvRes, (e) => setErr(errText(e))); }}>Check the file</Button>
            <Button variant="ghost" onClick={() => setCsv(MAP_CSV_EXAMPLE)}>Use the example</Button>
          </div>
          {csvRes && (
            <div data-testid="map-csv-result" className="space-y-2 text-sm">
              <p className="text-ink">{csvRes.lines.length} line{csvRes.lines.length === 1 ? "" : "s"} can be saved{csvRes.errors.length ? `, ${csvRes.errors.length} cannot` : ""}.</p>
              {csvRes.errors.length > 0 && <ul className="list-disc pl-5 text-danger" aria-label="Rows that cannot be saved">{csvRes.errors.map((e) => <li key={e.row}>Row {e.row}{e.code ? ` (${e.code})` : ""}: {e.message}</li>)}</ul>}
              {csvRes.lines.length > 0 && <Button variant="primary" onClick={() => void apply(csvRes.lines.map((l) => ({ code: l.code, reason_id: l.reason_id, machine_id: l.machine_id ?? null, model: l.model ?? null })), `Import ${csvRes.lines.length} fault lines`, "csv")}>Save {csvRes.lines.length} line{csvRes.lines.length === 1 ? "" : "s"}</Button>}
            </div>)}
        </div>
      </Card>
    </div>
  );
}
