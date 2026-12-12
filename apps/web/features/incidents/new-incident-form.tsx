"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, Field, Input, Select, cx } from "@/components/ui/primitives";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { createIncident, prefillIncident } from "./api";
import { SEVERITIES, localToIso, type OpenFrom } from "./logic";
import { SeenBefore } from "./side-panels";
import type { Prefill } from "./types";
import { openCreated } from "@/lib/open-created";

const SOURCE_TEXT: Record<string, string> = {
  live: "Prefilled from the machine's live fault",
  downtime: "Prefilled from the downtime event",
  troubleshoot: "Prefilled from the troubleshoot answer",
  machine: "Prefilled from the machine",
};

function toLocal(iso: string): string {
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

/** Every machine the user can see, for the picker (small plants: a few requests, bounded). */
async function allMachines(): Promise<Array<{ id: string; label: string }>> {
  const out: Array<{ id: string; label: string }> = [];
  for (const p of (await listPlants()).slice(0, 20)) {
    for (const l of (await listLines(p.id)).slice(0, 50)) {
      for (const m of await listMachines(l.id)) out.push({ id: m.id, label: `${m.name} · ${l.name}` });
    }
  }
  return out;
}

/** Phone-first: everything known is prefilled, so opening takes one tap on "Open incident". */
export function NewIncidentForm({ from }: { from: OpenFrom }) {
  const router = useRouter();
  const [pre, setPre] = useState<Prefill | null>(null);
  const [machines, setMachines] = useState<Array<{ id: string; label: string }> | null>(null);
  const [title, setTitle] = useState("");
  const [machineId, setMachineId] = useState<string>("");
  const [code, setCode] = useState("");
  const [severity, setSeverity] = useState(2);
  const [started, setStarted] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let live = true;
    prefillIncident(from).then((p) => {
      if (!live) return;
      setPre(p); setTitle(p.title); setMachineId(p.machine_id ?? ""); setCode(p.fault_code ?? "");
      setSeverity(p.severity); setStarted(toLocal(p.started_at));
    }, (e) => live && setError(e));
    allMachines().then((m) => live && setMachines(m), () => live && setMachines([]));
    return () => { live = false; };
  }, [from]);

  // "Seen before" follows the machine and fault code as the person types.
  useEffect(() => {
    if (!pre || (machineId === (pre.machine_id ?? "") && code === (pre.fault_code ?? ""))) return;
    const t = setTimeout(() => {
      prefillIncident({ machineId: machineId || null, code: code || null })
        .then((p) => setPre((cur) => (cur ? { ...cur, seen_before: p.seen_before, machine_id: machineId || null, fault_code: code || null } : cur)), () => {});
    }, 500);
    return () => clearTimeout(t);
  }, [machineId, code, pre]);

  async function submit() {
    setError(null);
    if (!title.trim()) { setError(new Error("Give the incident a short title, e.g. \"Filler stopped: infeed jam\".")); return; }
    setBusy(true);
    try {
      const i = await createIncident({ title: title.trim(), machine_id: machineId || null, severity,
        fault_code: code.trim() || null, started_at: localToIso(started), downtime_event_id: pre?.downtime_event_id ?? null });
      openCreated(`/incidents/${encodeURIComponent(i.id)}`);
    } catch (e) { setError(e); setBusy(false); }
  }

  if (!pre && error == null) return <p role="status" className="text-sm text-ink-muted">Preparing the form…</p>;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <Card className="px-4 py-4">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
          {pre && pre.source !== "blank" && <Badge tone="info">{SOURCE_TEXT[pre.source]}</Badge>}
          <Field label="What is wrong">
            <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Filler stopped: infeed jam" maxLength={200} autoFocus />
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Machine">
              <Select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
                <option value="">Not one machine / not sure</option>
                {pre?.machine_id && !machines?.some((m) => m.id === pre.machine_id) && (
                  <option value={pre.machine_id}>{pre.machine_name ?? "This machine"}</option>
                )}
                {(machines ?? []).map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              </Select>
            </Field>
            <Field label="Fault code (if shown)">
              <Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="F-231" className="font-mono" maxLength={40} />
            </Field>
          </div>
          <fieldset>
            <legend className="mb-1 text-xs font-medium text-ink">Severity</legend>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {SEVERITIES.map((s) => (
                <button key={s.value} type="button" aria-pressed={severity === s.value} onClick={() => setSeverity(s.value)} title={s.hint}
                  className={cx("min-h-12 rounded-md border px-3 py-2 text-left text-sm focus:outline-none focus:ring-2 focus:ring-accent",
                    severity === s.value ? "border-accent bg-accent-soft font-semibold text-accent-strong" : "border-line-strong bg-surface text-ink")}>
                  {s.label}
                </button>
              ))}
            </div>
          </fieldset>
          <Field label="Started" hint="When the machine stopped. Defaults to now.">
            <Input type="datetime-local" value={started} onChange={(e) => setStarted(e.target.value)} />
          </Field>
          {error != null && <ErrorNotice error={error} />}
          <Button type="submit" variant="primary" disabled={busy} className="w-full sm:w-auto">{busy ? "Opening…" : "Open incident"}</Button>
          <p className="text-xs text-ink-faint">This is a shared record for maintenance and engineering. It only reads from the line; nothing is sent to a PLC, MES or CMMS.</p>
        </form>
      </Card>
      {pre && (machineId || code) && <SeenBefore items={pre.seen_before} />}
    </div>
  );
}
