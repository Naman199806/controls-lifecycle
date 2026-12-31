"use client";
/** Does it add up (brief 379): for one machine and one shift, the counter at the start and the end as read, the
 *  difference, the parts in our numbers, and why they differ when they do. It only reads; no number changes. */
import { useState, type FormEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Select } from "@/components/ui/primitives";
import { useKpiLiveT } from "@/lib/i18n/kpilive";
import { reasonText, verdict } from "./adds-up-logic";
import { getAddsUp } from "./live-api";
import { clock } from "./live-logic";
import type { AddsUp, LiveCheck } from "./live-types";
import { usePartsReadT } from "@/lib/i18n/partsread";

export function AddsUpCard({ data, lineId }: { data: LiveCheck; lineId: string }) {
  const { t, locale } = useKpiLiveT();
  const { t: pt } = usePartsReadT();
  const machines = data.count_machines ?? [];
  const [machine, setMachine] = useState(data.count_machine_id ?? "");
  const [shift, setShift] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [got, setGot] = useState<AddsUp | null>(null);
  if (!machines.length || !data.shifts.length) return null;
  const machineId = machines.some((m) => m.id === machine) ? machine : machines[0].id;
  const chosen = data.shifts.find((s) => s.start === shift) ?? data.shifts[0];
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setGot(null);
    try {
      setGot(await getAddsUp(lineId, machineId, chosen));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const time = (iso: string) => clock(iso, data.time_zone, locale);
  const number = (x: number | null | undefined) => (x == null ? "—" : x.toLocaleString(locale));
  const cell = (label: string, value: number | null | undefined, at?: string) => (
    <div className="min-w-0">
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="text-base font-semibold tabular-nums text-ink">{number(value)}</dd>
      {at && <dd className="text-xs text-ink-faint">{t("kpilive.adds_read_at", { time: time(at) })}</dd>}
    </div>
  );
  return (
    <Card aria-label={t("kpilive.adds_title")}>
      <CardHeader title={t("kpilive.adds_title")} subtitle={t("kpilive.adds_sub")} />
      <form onSubmit={submit} className="grid items-end gap-3 px-4 py-3 sm:grid-cols-[1fr_1fr_auto]">
        <Field label={t("kpilive.adds_machine")}>
          <Select value={machineId} onChange={(e) => { setMachine(e.target.value); setGot(null); }}>
            {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </Select>
        </Field>
        <Field label={t("kpilive.adds_shift")}>
          <Select value={chosen.start} onChange={(e) => { setShift(e.target.value); setGot(null); }}>
            {data.shifts.map((s) => <option key={s.key} value={s.start}>{s.label}</option>)}
          </Select>
        </Field>
        <Button type="submit" variant="primary" disabled={busy}>{t("kpilive.adds_check")}</Button>
      </form>
      {error != null && <div className="px-4 pb-3"><ErrorNotice error={error} /></div>}
      {got && (
        <div className="border-t border-line px-4 py-3">
          <p role="status" className="text-sm font-medium text-ink">{verdict(t, got)}</p>
          {got.status !== "cannot_say" && (
            <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {cell(t("kpilive.adds_counter_start"), got.counter_start?.value, got.counter_start?.at)}
              {cell(t("kpilive.adds_counter_end"), got.counter_end?.value, got.counter_end?.at)}
              {cell(t("kpilive.adds_difference"), got.difference)}
              {cell(t("kpilive.adds_parts"), got.parts == null ? got.parts : got.parts + (got.parts_not_read ?? 0))}
            </dl>
          )}
          {!!(got.parts_not_read || got.parts_not_read_at_least) && (
            <p className="mt-3 text-sm text-ink" data-parts-not-read>
              {pt(got.parts_not_read_at_least ? "partsread.adds_least" : "partsread.adds", { total: number((got.parts ?? 0) + (got.parts_not_read ?? 0)), n: number(got.parts_not_read ?? 0) })}
              <span className="block text-ink-muted">{pt("partsread.rule")}</span>
              {got.parts_not_read_at_least && <span className="block text-ink-muted">{pt("partsread.reset")}</span>}
            </p>
          )}
          {(got.reasons ?? []).length > 0 && (
            <ul aria-label={t("kpilive.adds_why_label")} className="mt-3 space-y-1 text-sm text-ink">
              {(got.reasons ?? []).map((r, i) => <li key={`${r.kind}-${i}`}>{reasonText(t, r, time)}</li>)}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
