"use client";
/** HMI setup for one machine (engineers): alarm map import + review, alarm history import, auto-open incident,
 *  view-only HMI links and the printable QR sticker. Meant for the machine settings page (Integration notes);
 *  also served at /hmi/setup/{machine_id}. Nothing here writes to an HMI or PLC. */
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, Card, CardHeader, EmptyState, Field, Input, Skeleton, Stat, Table, Td, Th,
} from "@/components/ui/primitives";
import { useLoad } from "./use-load";
import {
  confirmAlarmMap, createHmiToken, downloadSticker, getHmiSettings, getMapReview, listAlarmMap, listHmiTokens,
  putHmiSettings, revokeHmiToken, uploadAlarmHistory, uploadAlarmMap,
} from "./api";
import { viewUrl } from "./logic";
import type { HistoryImport, HmiTokenCreated } from "./types";
import { useHandoff } from "@/features/add-files/use-handoff";

const FORMAT: Record<string, string> = {
  factorytalk_view: "FactoryTalk View alarms", factorytalk_ae: "FactoryTalk Alarms and Events", wincc: "WinCC alarm list",
  weintek: "Weintek alarm list", proface: "Pro-face alarm list", generic: "Alarm list",
};

function FilePick({ label, accept, onPick, busy }: { label: string; accept: string; onPick: (f: File) => void; busy: boolean }) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <>
      <input ref={ref} type="file" accept={accept} className="sr-only" aria-label={label}
        onChange={(e) => { const f = e.target.files?.[0]; if (f) onPick(f); e.target.value = ""; }} />
      <Button variant="primary" disabled={busy} onClick={() => ref.current?.click()}>{busy ? "Reading file…" : label}</Button>
    </>
  );
}

export function AlarmMapReview({ machineId }: { machineId: string }) {
  const rows = useLoad(() => listAlarmMap(machineId), [machineId]);
  const review = useLoad(() => getMapReview(machineId), [machineId]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);
  const reload = () => { rows.reload(); review.reload(); };

  async function upload(f: File) {
    setBusy(true); setError(null); setNote(null);
    try {
      const r = await uploadAlarmMap(machineId, f);
      setNote(`${FORMAT[r.format] ?? r.format}: ${r.created} new, ${r.updated} changed, ${r.unchanged} unchanged` +
        (r.bad_rows.length ? `, ${r.bad_rows.length} rows skipped (${r.bad_rows[0].reason})` : "") + ".");
      reload();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  async function confirmAll() {
    setBusy(true); setError(null);
    try {
      const r = await confirmAlarmMap(machineId);
      setNote(`${r.confirmed} alarms confirmed. Collectors pick up the map on their next start.`);
      reload();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  useHandoff("hmi_alarm_map", (f) => void upload(f));
  const rv = review.data;
  return (
    <Card>
      <CardHeader title="Alarm map"
        subtitle="Which HMI alarm means which fault code. Import the HMI's alarm export, check it, then confirm."
        actions={<FilePick label="Import alarm export" accept=".xml,.csv,.xlsx" onPick={upload} busy={busy} />} />
      <div className="space-y-4 px-4 py-3">
        <p className="text-xs text-ink-muted">
          FactoryTalk View alarm XML, FactoryTalk Alarms and Events XML, WinCC (TIA Portal) alarm list CSV or XLSX,
          Weintek or Pro-face alarm CSV. Rows start as proposed: only confirmed rows are decoded by collectors.
        </p>
        {note && <p role="status" className="rounded-md bg-info-soft px-3 py-2 text-sm text-info">{note}</p>}
        {error != null && <ErrorNotice error={error} />}
        {rv && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Alarms" value={rv.total} />
            <Stat label="To confirm" value={rv.proposed} tone={rv.proposed ? "accent" : undefined} />
            <Stat label="Confirmed" value={rv.confirmed} />
            <Stat label="Not in fault library" value={rv.unmatched_codes.length} tone={rv.unmatched_codes.length ? "danger" : undefined}
              hint="Add these from the manual on the Troubleshoot tab" />
          </div>
        )}
        {rv && rv.unmatched_codes.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold">Fault codes with no confirmed meaning yet</h3>
            <p className="mt-1 flex flex-wrap gap-1.5">{rv.unmatched_codes.map((c) => <Badge key={c} tone="danger">{c}</Badge>)}</p>
          </div>
        )}
        {rows.error != null ? <ErrorNotice error={rows.error} /> : !rows.data ? (
          <div className="space-y-2" aria-label="Loading alarm map">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-8" />)}</div>
        ) : rows.data.items.length === 0 ? (
          <EmptyState title="No alarm map yet" body="Import the alarm export from the HMI project to map alarms to fault codes." />
        ) : (
          <>
          <ul className="divide-y divide-line rounded-lg border border-line md:hidden">
            {rows.data.items.map((r) => (
              <li key={r.id} className="px-3 py-2 text-sm">
                <div className="flex items-start justify-between gap-2">
                  <span className="font-semibold">{r.alarm_number} · {r.alarm_text}</span>
                  {r.status === "confirmed" ? <Badge tone="success">Confirmed</Badge> : <Badge tone="accent">To confirm</Badge>}
                </div>
                <div className="mt-0.5 break-all font-mono text-xs text-ink-muted">
                  Fault {r.fault_code} · {r.tag ?? "-"}{r.bit != null ? ` bit ${r.bit}` : r.trigger_value ? ` = ${r.trigger_value}` : ""}
                </div>
              </li>
            ))}
          </ul>
          <div className="hidden overflow-x-auto md:block">
            <Table>
              <thead><tr><Th>Alarm</Th><Th>Text</Th><Th>Fault code</Th><Th>Trigger</Th><Th>Status</Th></tr></thead>
              <tbody>
                {rows.data.items.map((r) => (
                  <tr key={r.id}>
                    <Td className="font-mono">{r.alarm_number}</Td>
                    <Td>{r.alarm_text}</Td>
                    <Td className="font-mono">{r.fault_code}</Td>
                    <Td className="font-mono text-xs">{r.tag ?? "-"}{r.bit != null ? ` bit ${r.bit}` : r.trigger_value ? ` = ${r.trigger_value}` : ""}</Td>
                    <Td>{r.status === "confirmed" ? <Badge tone="success">Confirmed</Badge> : <Badge tone="accent">To confirm</Badge>}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          </>
        )}
        {rv && rv.proposed > 0 && (
          <div className="flex justify-end">
            <Button variant="primary" disabled={busy} onClick={confirmAll}>Confirm {rv.proposed} alarms</Button>
          </div>
        )}
      </div>
    </Card>
  );
}

export function AlarmHistoryImport({ machineId }: { machineId: string }) {
  const [tz, setTz] = useState(() => (typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [res, setRes] = useState<HistoryImport | null>(null);
  async function upload(f: File) {
    setBusy(true); setError(null);
    try { setRes(await uploadAlarmHistory(machineId, f, tz || undefined)); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  useHandoff("hmi_alarm_log", (f) => void upload(f));
  return (
    <Card>
      <CardHeader title="Alarm history" subtitle="For lines with no live connection: past HMI alarms become stops."
        actions={<FilePick label="Import alarm log" accept=".csv,.xlsx" onPick={upload} busy={busy} />} />
      <div className="space-y-3 px-4 py-3">
        <Field label="Time zone of the HMI clock" hint="Alarm logs store local time without an offset.">
          <Input value={tz} onChange={(e) => setTz(e.target.value)} placeholder="Europe/Berlin" className="max-w-xs" />
        </Field>
        {error != null && <ErrorNotice error={error} />}
        {res && (
          <p role="status" className="text-sm">
            {res.imported} alarm stops imported{res.still_active ? `, ${res.still_active} still active at the end of the file (not stored)` : ""}.
            {res.unmapped.length > 0 && <> Alarms not in the map: {res.unmapped.slice(0, 10).join(", ")}.</>}
          </p>
        )}
      </div>
    </Card>
  );
}

export function HmiLinks({ machineId }: { machineId: string }) {
  const settings = useLoad(() => getHmiSettings(machineId), [machineId]);
  const tokens = useLoad(() => listHmiTokens(machineId), [machineId]);
  const [label, setLabel] = useState("");
  const [made, setMade] = useState<HmiTokenCreated | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const origin = typeof window !== "undefined" ? window.location.origin : "";

  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <Card>
      <CardHeader title="HMI view" subtitle="Show the answer on the lineside HMI: the fault, first checks, spares and the open incident. View only." />
      <div className="space-y-4 px-4 py-3">
        {error != null && <ErrorNotice error={error} />}
        {settings.data && (
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-accent" checked={settings.data.auto_open_incident} disabled={busy}
              onChange={(e) => run(async () => { await putHmiSettings(machineId, e.target.checked); settings.reload(); })} />
            <span>
              Open an incident automatically on a new live fault when none is open
              {!settings.data.incidents_available && <span className="block text-xs text-ink-muted">Takes effect once incidents are turned on for this workspace.</span>}
            </span>
          </label>
        )}
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
          e.preventDefault();
          run(async () => { setMade(await createHmiToken(machineId, label)); setLabel(""); tokens.reload(); });
        }}>
          <Field label="New HMI link"><Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Line 1 HMI panel" maxLength={200} /></Field>
          <Button type="submit" variant="primary" disabled={busy}>Create link</Button>
          <Button type="button" disabled={busy} onClick={() => run(async () => {
            const ok = await downloadSticker(machineId, origin);
            if (!ok) setError(new Error("The QR sticker needs the API (mock mode has none)."));
            tokens.reload();
          })}>Download QR sticker</Button>
        </form>
        {made && (
          <div role="status" className="rounded-md border border-accent bg-accent-soft px-3 py-2 text-sm">
            <p className="font-semibold">Copy this link now: it is shown once.</p>
            <p className="mt-1 break-all font-mono text-xs">{viewUrl(origin, made.view_path)}</p>
            <p className="mt-1 text-xs text-ink-muted">Open it in the HMI&apos;s web browser control. It works for this machine only and can be revoked below.</p>
          </div>
        )}
        {tokens.error != null ? <ErrorNotice error={tokens.error} /> : !tokens.data ? <Skeleton className="h-16" /> :
          tokens.data.length === 0 ? <EmptyState title="No HMI links yet" body="Create a link for each HMI panel or print a QR sticker." /> : (
            <div className="overflow-x-auto"><Table>
              <thead><tr><Th>Link</Th><Th>Last used</Th><Th>Status</Th><Th><span className="sr-only">Actions</span></Th></tr></thead>
              <tbody>
                {tokens.data.map((t) => (
                  <tr key={t.id}>
                    <Td>{t.label ?? "HMI link"} <span className="font-mono text-xs text-ink-muted">{t.prefix}…</span></Td>
                    <Td className="text-xs">{t.last_used_at ? new Date(t.last_used_at).toLocaleString() : "Never"}</Td>
                    <Td>{t.revoked_at ? <Badge>Revoked</Badge> : <Badge tone="success">Active</Badge>}</Td>
                    <Td className="text-right">
                      {!t.revoked_at && <Button size="sm" variant="danger" disabled={busy}
                        onClick={() => run(async () => { await revokeHmiToken(machineId, t.id); tokens.reload(); })}>Revoke</Button>}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table></div>
          )}
        <p className="text-xs text-ink-muted">
          The HMI never needs the internet: point it at the on-site collector or the plant DMZ (docs/integrations/hmi.md).
        </p>
      </div>
    </Card>
  );
}

export function HmiSetup({ machineId }: { machineId: string }) {
  return (
    <div className="grid min-w-0 grid-cols-1 gap-4 [&>*]:min-w-0">
      <AlarmMapReview machineId={machineId} />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 [&>*]:min-w-0">
        <HmiLinks machineId={machineId} />
        <AlarmHistoryImport machineId={machineId} />
      </div>
    </div>
  );
}
