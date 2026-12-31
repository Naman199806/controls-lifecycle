"use client";
/**
 * Our live number next to the plant's (brief 369): "does your OEE match ours, and if not, why?". Per shift: theirs and
 * ours side by side with where each came from, the difference split into causes, what is left unexplained, and the
 * verdict against the limits agreed with the plant. The largest unexplained stops are listed to walk to.
 */
import { useState, type FormEvent, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Answer, Details } from "@/components/ui/page-parts";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { useKpiLiveT } from "@/lib/i18n/kpilive";
import { AddsUpCard } from "./adds-up";
import { addNote, agreeLimits, stateMethod, typeTheirs } from "./live-api";
import { METRICS, answer, clock, figure, largest, signed, sourceText, statusText, theirEdge, typedNumber } from "./live-logic";
import type { LiveCheck, LiveMetric, LiveShift, LiveStopPair, MetricName } from "./live-types";
import { PartsNotReadNote } from "@/features/parts-read/note";

const TONE = { inside: "success", outside: "danger", not_compared: "neutral", no_limits: "info" } as const;

export function LiveView({ data, lineId, onChanged }: { data: LiveCheck; lineId: string; onChanged: () => void }) {
  const { t, locale } = useKpiLiveT();
  const say = answer(t, data);
  const stops = largest(data);
  const first = data.shifts.find((s) => s.status === "outside") ?? data.shifts.find((s) => s.status !== "not_compared") ?? data.shifts[0];
  return (
    <div className="space-y-6">
      <Answer tone={say.tone} source={t("kpilive.how")}>{say.text}</Answer>
      {data.missing.length > 0 && (
        <ul aria-label={t("kpilive.missing_label")} className="space-y-1 text-sm text-ink-muted">
          {data.missing.map((x) => <li key={x}>{t(`kpilive.missing_${x}`)}</li>)}
        </ul>
      )}
      <Terms data={data} lineId={lineId} onChanged={onChanged} />
      <AddsUpCard data={data} lineId={lineId} />
      {stops.length > 0 && (
        <Card aria-label={t("kpilive.largest")}>
          <CardHeader title={t("kpilive.largest")} subtitle={t("kpilive.largest_sub")} />
          <ul className="divide-y divide-line">
            {stops.map((x) => (
              <li key={x.key} className="px-4 py-3">
                <div className="mb-1 text-xs text-ink-muted">{x.label} · {t("kpilive.apart", { n: Math.abs(x.pair.minutes) })}</div>
                <Pair pair={x.pair} zone={data.time_zone} />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {data.shifts.length === 0 ? <EmptyState title={t("kpilive.none")} body={t("kpilive.none_body")} /> : (
        <section aria-label={t("kpilive.shifts")} className="space-y-3">
          {data.shifts.map((s) => (
            <Details key={s.key} summary={s.label} open={s.key === first?.key} className="[&>summary]:flex-wrap [&>summary>span:first-of-type]:whitespace-nowrap"
              hint={<Badge tone={TONE[s.status]}>{statusText(t, s)}</Badge>}>
              <Shift shift={s} zone={data.time_zone} locale={locale} lineId={lineId} onChanged={onChanged} />
            </Details>
          ))}
        </section>
      )}
    </div>
  );
}

function Pair({ pair, zone }: { pair: LiveStopPair; zone: string }) {
  const { t, locale } = useKpiLiveT();
  const side = (label: string, s: LiveStopPair["ours"]) => (
    <div className="min-w-0 rounded-md border border-line px-3 py-2">
      <div className="text-xs font-medium text-ink-muted">{label}</div>
      {s ? (
        <div className="text-sm text-ink">
          <span className="tabular-nums">{clock(s.start, zone, locale)}–{clock(s.end, zone, locale)}</span> · {t("kpilive.min", { n: s.minutes })}
          {s.reason && <div className="break-words text-ink-muted">{s.reason}</div>}
        </div>
      ) : <div className="text-sm text-ink-muted">{t("kpilive.no_stop")}</div>}
    </div>
  );
  return <div className="grid grid-cols-2 gap-2">{side(t("kpilive.ours"), pair.ours)}{side(t("kpilive.theirs"), pair.theirs)}</div>;
}

function Metric({ row }: { row: LiveMetric }) {
  const { t } = useKpiLiveT();
  const side = (label: string, value: number | null, source: string | null) => (
    <div className="min-w-0">
      <div className="text-xs text-ink-muted">{label}</div>
      <div className="text-base font-semibold tabular-nums text-ink">{figure(t, row.metric, value)}</div>
      <div className="break-words text-xs text-ink-faint">{sourceText(t, source)}</div>
    </div>
  );
  return (
    <li data-metric={row.metric} className="border-t border-line py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-ink">{t(`kpilive.m_${row.metric}`)}</h3>
        {row.inside === false && <Badge tone="danger">{t("kpilive.over", { n: row.limit ?? 0 })}</Badge>}
        {row.inside === true && <Badge tone="success">{t("kpilive.within", { n: row.limit ?? 0 })}</Badge>}
        {row.parts_cancel && <Badge tone="accent">{t("kpilive.cancel")}</Badge>}
      </div>
      <div className="mt-1 grid grid-cols-3 gap-3">
        {side(t("kpilive.theirs"), row.theirs, row.theirs_source)}
        {side(t("kpilive.ours"), row.ours, row.ours_source)}
        <div>
          <div className="text-xs text-ink-muted">{t("kpilive.difference")}</div>
          <div className="text-base font-semibold tabular-nums text-ink">{signed(t, row.metric, row.difference)}</div>
        </div>
      </div>
      {row.difference != null && (row.parts.length > 0 || Math.abs(row.not_explained ?? 0) >= 0.05) && (
        <ul aria-label={t("kpilive.why_label")} className="mt-2 space-y-0.5 text-sm">
          {row.parts.map((p) => (
            <li key={p.cause} className="flex justify-between gap-3">
              <span className="text-ink-muted">{t(`kpilive.c_${p.cause}`)}{p.minutes != null ? ` (${t("kpilive.min", { n: Math.round(p.minutes * 10) / 10 })})` : ""}</span>
              <span className="tabular-nums text-ink">{signed(t, row.metric, p.amount)}</span>
            </li>
          ))}
          {Math.abs(row.not_explained ?? 0) >= 0.05 && (
            <li className="flex justify-between gap-3 font-medium text-ink">
              <span>{t("kpilive.not_explained")}</span>
              <span className="tabular-nums">{signed(t, row.metric, row.not_explained)}</span>
            </li>
          )}
        </ul>
      )}
    </li>
  );
}

function Shift({ shift, zone, locale, lineId, onChanged }: { shift: LiveShift; zone: string; locale: string; lineId: string; onChanged: () => void }) {
  const { t } = useKpiLiveT();
  const span = (a: string, b: string) => `${clock(a, zone, locale)}–${clock(b, zone, locale)}`;
  const ours = (metric: string) => shift.metrics.find((m) => m.metric === metric)?.ours ?? 0;
  return (
    <div>
      <p className="text-xs text-ink-muted">
        {t("kpilive.our_shift", { span: span(shift.start, shift.end), zone })}
        {shift.their_start && shift.their_end && (shift.their_start !== shift.start || shift.their_end !== shift.end)
          ? ` · ${t("kpilive.their_shift", { span: span(shift.their_start, shift.their_end) })}` : ""}
        {shift.unread_minutes > 0 ? ` · ${t("kpilive.unread", { n: shift.unread_minutes })}` : ""}
      </p>
      <PartsNotReadNote value={shift.parts_not_read} counted={ours("good") - (shift.parts_not_read?.good ?? 0)}
        rejects={ours("rejects") - (shift.parts_not_read?.reject ?? 0)} className="mt-2" />
      <ul>{shift.metrics.map((m) => <Metric key={m.metric} row={m} />)}</ul>
      {(shift.notes ?? []).length > 0 && (
        <ul aria-label={t("kpilive.notes")} className="space-y-1 text-sm">
          {(shift.notes ?? []).map((n) => (
            <li key={`${n.at}-${n.metric}`} className="rounded-md bg-surface-sunken px-3 py-2">
              <span className="font-medium text-ink">{t(`kpilive.m_${n.metric}`)}: {t(`kpilive.stance_${n.stance}`)}</span>
              <span className="text-ink"> {n.reason}</span>
              <span className="block text-xs text-ink-muted">{n.name} · {new Date(n.at).toLocaleString(locale, { timeZone: zone })}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <Details summary={t("kpilive.note_add")}><NoteForm shift={shift} lineId={lineId} onChanged={onChanged} /></Details>
        <Details summary={t("kpilive.type")}><TypeForm shift={shift} zone={zone} lineId={lineId} onChanged={onChanged} /></Details>
      </div>
    </div>
  );
}

/** A form that saves, says so, and shows why when it cannot. */
function Saver({ label, save, onChanged, children }: { label: string; save: () => Promise<void>; onChanged: () => void; children: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await save();
      onChanged();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      {children}
      {error != null && <ErrorNotice error={error} />}
      <Button type="submit" variant="primary" disabled={busy}>{label}</Button>
    </form>
  );
}

function NoteForm({ shift, lineId, onChanged }: { shift: LiveShift; lineId: string; onChanged: () => void }) {
  const { t } = useKpiLiveT();
  const [metric, setMetric] = useState<MetricName>("downtime_minutes");
  const [stance, setStance] = useState<"right" | "wrong">("right");
  const [name, setName] = useState("");
  const [reason, setReason] = useState("");
  return (
    <Saver label={t("kpilive.note_save")} onChanged={onChanged}
      save={() => addNote(lineId, { shift_start: shift.start, metric, stance, name, reason })}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("kpilive.measure")}>
          <Select value={metric} onChange={(e) => setMetric(e.target.value as MetricName)}>
            {METRICS.map((m) => <option key={m} value={m}>{t(`kpilive.m_${m}`)}</option>)}
          </Select>
        </Field>
        <Field label={t("kpilive.stance")}>
          <Select value={stance} onChange={(e) => setStance(e.target.value as "right" | "wrong")}>
            <option value="right">{t("kpilive.stance_right")}</option>
            <option value="wrong">{t("kpilive.stance_wrong")}</option>
          </Select>
        </Field>
      </div>
      <Field label={t("kpilive.reason")}><Input required maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      <Field label={t("kpilive.your_name")}><Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <p className="text-xs text-ink-muted">{t("kpilive.note_hint")}</p>
    </Saver>
  );
}

function TypeForm({ shift, zone, lineId, onChanged }: { shift: LiveShift; zone: string; lineId: string; onChanged: () => void }) {
  const { t } = useKpiLiveT();
  const [name, setName] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const box = (key: string, label: string, type = "text") => (
    <Field label={label}>
      <Input type={type} inputMode={type === "text" ? "decimal" : undefined} value={values[key] ?? ""}
        onChange={(e) => setValues({ ...values, [key]: e.target.value })} />
    </Field>
  );
  const save = () => {
    const n = (k: string) => typedNumber(values[k] ?? "");
    const both = values.from && values.to;
    return typeTheirs(lineId, {
      shift_start: shift.start, name, good: n("good"), rejects: n("rejects"), downtime_minutes: n("downtime_minutes"),
      stops: n("stops"), availability: n("availability"), oee: n("oee"), ideal_cycle_seconds: n("cycle"),
      their_start: both ? theirEdge(shift.start, values.from, zone) : null,
      their_end: both ? theirEdge(shift.end, values.to, zone) : null,
    });
  };
  return (
    <Saver label={t("kpilive.type_save")} save={save} onChanged={onChanged}>
      <div className="grid grid-cols-2 gap-3">
        {METRICS.map((m) => <div key={m}>{box(m, t(`kpilive.m_${m}`))}</div>)}
        {box("cycle", t("kpilive.cycle"))}
        <div />
        {box("from", t("kpilive.their_from"), "time")}
        {box("to", t("kpilive.their_to"), "time")}
      </div>
      <Field label={t("kpilive.your_name")}><Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></Field>
    </Saver>
  );
}

function Terms({ data, lineId, onChanged }: { data: LiveCheck; lineId: string; onChanged: () => void }) {
  const { t, locale } = useKpiLiveT();
  const day = (iso: string) => new Date(iso).toLocaleDateString(locale, { timeZone: data.time_zone });
  const within = (m: string, n: number) => m === "availability" || m === "oee" ? t("kpilive.points", { n: `±${n}` }) : `±${figure(t, m, n)}`;
  const listed = (values: Record<string, number | null | undefined>) =>
    METRICS.filter((m) => values[m] != null).map((m) => `${t(`kpilive.m_${m}`)} ${within(m, values[m]!)}`).join(" · ");
  return (
    <Card aria-label={t("kpilive.limits")} className="space-y-3 p-4">
      <div>
        <h2 className="text-sm font-semibold text-ink">{t("kpilive.limits")}</h2>
        {data.limits ? (
          <p className="mt-1 text-sm text-ink">{listed(data.limits.values)}
            <span className="block text-xs text-ink-muted">{t("kpilive.agreed_by", { name: data.limits.agreed_by, date: day(data.limits.at) })}</span>
          </p>
        ) : <p className="mt-1 text-sm text-ink-muted">{t("kpilive.no_limits")}</p>}
        {data.earlier_limits.map((old) => (
          <p key={old.at} className="mt-1 text-xs text-ink-muted">{t("kpilive.changed", { name: old.agreed_by, date: day(old.at) })} {listed(old.values)}</p>
        ))}
        {data.limits_agreed_after_start && <p className="mt-1 text-xs text-accent-strong">{t("kpilive.after_start")}</p>}
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <Details summary={t("kpilive.limits_set")}>
          {data.has_pilot ? <LimitsForm data={data} lineId={lineId} onChanged={onChanged} />
            : <p className="text-sm text-ink-muted">{t("kpilive.need_pilot")}</p>}
        </Details>
        <Details summary={t("kpilive.method")}><MethodForm key={data.method?.at ?? "none"} data={data} lineId={lineId} onChanged={onChanged} /></Details>
      </div>
    </Card>
  );
}

function LimitsForm({ data, lineId, onChanged }: { data: LiveCheck; lineId: string; onChanged: () => void }) {
  const { t } = useKpiLiveT();
  const [name, setName] = useState("");
  const [values, setValues] = useState<Record<string, string>>((): Record<string, string> =>
    Object.fromEntries(METRICS.map((m) => [m, data.limits?.values[m]?.toString() ?? ""])));
  return (
    <Saver label={t("kpilive.limits_save")} onChanged={onChanged}
      save={() => agreeLimits(lineId, { name, values: Object.fromEntries(METRICS.map((m) => [m, typedNumber(values[m])])) })}>
      <div className="grid grid-cols-2 gap-3">
        {METRICS.map((m) => (
          <Field key={m} label={t(`kpilive.l_${m}`)}>
            <Input inputMode="decimal" value={values[m]} onChange={(e) => setValues({ ...values, [m]: e.target.value })} />
          </Field>
        ))}
      </div>
      <Field label={t("kpilive.agreed_name")}><Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></Field>
    </Saver>
  );
}

function MethodForm({ data, lineId, onChanged }: { data: LiveCheck; lineId: string; onChanged: () => void }) {
  const { t } = useKpiLiveT();
  const was = data.method?.values;
  const [planned, setPlanned] = useState(was?.planned_counted_as_downtime ?? false);
  const [short, setShort] = useState(was?.short_stop_minutes?.toString() ?? "");
  const [machine, setMachine] = useState(data.count_machine_id ?? "");
  const [name, setName] = useState("");
  return (
    <Saver label={t("kpilive.method_save")} onChanged={onChanged}
      save={() => stateMethod(lineId, { name, values: {
        planned_counted_as_downtime: planned, short_stop_minutes: typedNumber(short), count_machine_id: machine || null } })}>
      <label className="flex min-h-10 items-center gap-2 text-sm text-ink">
        <input type="checkbox" checked={planned} onChange={(e) => setPlanned(e.target.checked)} />
        {t("kpilive.planned_counted")}
      </label>
      <Field label={t("kpilive.short")}><Input inputMode="decimal" value={short} onChange={(e) => setShort(e.target.value)} /></Field>
      {data.count_machines.length > 1 && (
        <Field label={t("kpilive.count_machine")}>
          <Select value={machine} onChange={(e) => setMachine(e.target.value)}>
            <option value="">{t("kpilive.choose")}</option>
            {data.count_machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </Select>
        </Field>
      )}
      <Field label={t("kpilive.agreed_name")}><Input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></Field>
    </Saver>
  );
}
