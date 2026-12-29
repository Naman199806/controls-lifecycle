"use client";
/** Before the run: the machine, the person, the length, and the limits it will be held to. */
import { useState, type FormEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, Field, Input, Select } from "@/components/ui/primitives";
import { useMachineTestT } from "@/lib/i18n/machinetest";
import { startRun, type Report } from "./api";
import { WrittenLimits } from "./limits";

export function StartForm({ connectionId, machines, onStarted }:
  { connectionId: string; machines: { id: string; name: string }[]; onStarted: (r: Report) => void }) {
  const { t } = useMachineTestT();
  const [machine, setMachine] = useState("");
  const [person, setPerson] = useState("");
  const [minutes, setMinutes] = useState("120");
  const [cycle, setCycle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const chosen = machines.find((m) => m.id === machine) ?? machines[0];
  const slow = Number(cycle) > 0 ? Number(cycle) : undefined;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!chosen) return;
    setBusy(true); setError(null);
    try {
      onStarted(await startRun(connectionId, { machine_id: chosen.id, person_name: person.trim(),
        minutes: Number(minutes), plc_cycle_s: slow }, chosen.name));
    } catch (err) { setError(err); } finally { setBusy(false); }
  }

  return (
    <Card>
      <form onSubmit={submit} className="space-y-4 p-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("machinetest.machine")}>
            <Select className="h-11 w-full" value={chosen?.id ?? ""} onChange={(e) => setMachine(e.target.value)}>
              {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
          </Field>
          <Field label={t("machinetest.person")}>
            <Input className="h-11 w-full" required maxLength={120} value={person} onChange={(e) => setPerson(e.target.value)} />
          </Field>
          <Field label={t("machinetest.minutes")} hint={t("machinetest.minutes_hint")}>
            <Input className="h-11 w-full" type="number" required min={30} max={480} value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          </Field>
          <Field label={t("machinetest.cycle")}>
            <Input className="h-11 w-full" type="number" min={1} max={600} value={cycle} onChange={(e) => setCycle(e.target.value)} />
          </Field>
        </div>
        <WrittenLimits limits={{ minutes: Number(minutes), stop_s: Math.max(10, slow ?? 0), counter_read_s: 10, clock_s: 10,
          late_p95_s: 60, read_share: 0.98, min_minutes: 30, pull_minutes: 4 }} />
        {error != null && <ErrorNotice error={error} />}
        <Button type="submit" variant="primary" className="h-12 w-full sm:w-auto" disabled={busy || !chosen || !person.trim()}>
          {t("machinetest.start")}
        </Button>
      </form>
    </Card>
  );
}
