"use client";
/**
 * Settings › Notifications › My notifications (brief 109): which summaries reach me, when, and on which channel.
 * Defaults come from my persona (brief 104); every change is mine only. Team channels (Teams, Slack) post to the
 * company's channel, set up by an owner or admin below.
 */
import { useEffect, useState } from "react";
import { Form, SaveBar, SavedNotice, UnsavedGuard, useFieldErrors } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, Input, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { PERSONA_LABEL } from "@/features/personas/logic";
import { usePersona } from "@/features/personas/persona-provider";
import { prefErrors, prefOrder, sameJson } from "./settings-errors";
import { getMyNotifications, resetMyNotifications, saveMyNotifications } from "./api";
import {
  cadenceOf, CHANNEL_LABEL, CHANNELS, describeSchedule, formatSchedule, KIND_INFO, parseSchedule, toBody, toForm, toggleChannel,
  unconfiguredPicks, WEEKDAY_LABEL, WEEKDAYS, type Pref, type PrefsForm, type SettingsChannel, type Weekday,
} from "./logic";

function ScheduleInput({ pref, onChange, invalid }: { pref: Pref; onChange: (s: string) => void; invalid: boolean }) {
  const cadence = cadenceOf(pref.kind);
  const s = parseSchedule(pref.schedule);
  if (cadence === "shift_end" || cadence === "immediate") {
    return <span className="text-sm text-ink-muted">{describeSchedule(cadence)}</span>;
  }
  const at = s && "at" in s ? s.at : "";
  if (cadence === "daily") {
    return (
      <Input type="time" aria-label={`${KIND_INFO[pref.kind].label}: time`} aria-invalid={invalid || undefined} className="w-32" value={at}
        onChange={(e) => onChange(formatSchedule({ every: "daily", at: e.target.value }))} disabled={!pref.enabled} />
    );
  }
  const day: Weekday = s && s.every === "weekly" ? s.day : "mon";
  return (
    <div className="flex flex-wrap gap-2">
      <Select aria-label={`${KIND_INFO[pref.kind].label}: day`} className="w-auto min-w-32" value={day} disabled={!pref.enabled}
        onChange={(e) => onChange(formatSchedule({ every: "weekly", day: e.target.value as Weekday, at: at || "07:00" }))}>
        {WEEKDAYS.map((d) => <option key={d} value={d}>{WEEKDAY_LABEL[d]}</option>)}
      </Select>
      <Input type="time" aria-label={`${KIND_INFO[pref.kind].label}: time`} aria-invalid={invalid || undefined} className="w-32" value={at}
        onChange={(e) => onChange(formatSchedule({ every: "weekly", day, at: e.target.value }))} disabled={!pref.enabled} />
    </div>
  );
}

export function MyNotificationsPanel({ configured }: { configured: Set<SettingsChannel> | null }) {
  const { persona } = usePersona();
  const [form, setForm] = useState<PrefsForm | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [status, setStatus] = useState("");
  const [saved, setSaved] = useState(false);
  const [base, setBase] = useState<PrefsForm | null>(null);
  const [busy, setBusy] = useState(false);
  const fe = useFieldErrors("my-notifications", form ? prefErrors(form) : {}, form ? prefOrder(form) : []);

  useEffect(() => {
    if (!persona) return;
    let live = true;
    getMyNotifications(persona).then((p) => { if (live) { setForm(toForm(p)); setBase(toForm(p)); } }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [persona]);

  if (error != null && !form) return <ErrorNotice error={error} />;
  if (!form || !persona) return <SkeletonRows rows={5} label="Loading notification settings" />;
  const dirty = base != null && !sameJson(base, form);
  const missing = configured ? unconfiguredPicks(form, configured) : [];
  const setItem = (i: number, patch: Partial<Pref>) => {
    setForm({ ...form, items: form.items.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
    setStatus(""); setSaved(false);
  };
  const save = async () => {
    setBusy(true); setError(null);
    try { const next = toForm(await saveMyNotifications(toBody(form), persona)); setForm(next); setBase(next); fe.reset(); setSaved(true); setStatus(""); }
    catch (e) { setError(e); } finally { setBusy(false); }
  };
  const reset = async () => {
    setBusy(true); setError(null);
    try { const next = toForm(await resetMyNotifications(persona)); setForm(next); setBase(next); setSaved(false); setStatus(`Back to the ${PERSONA_LABEL[persona].toLowerCase()} defaults.`); }
    catch (e) { setError(e); } finally { setBusy(false); }
  };

  return (
    <Card>
      <CardHeader title="My notifications"
        subtitle={`Defaults for your role (${PERSONA_LABEL[persona]}). Numbers in every summary come from fixed rules; AI only words them and cites each figure.`} />
      <Form label="My notifications" onSubmit={fe.handleSubmit(save)} summary={fe.summary} summaryRef={fe.summaryRef} className="space-y-4 p-4">
        <UnsavedGuard dirty={dirty} />
        {error != null && <ErrorNotice error={error} />}
        <ul className="divide-y divide-line rounded-md border border-line">
          {form.items.map((it, i) => {
            const info = KIND_INFO[it.kind];
            const err = fe.errorFor(it.kind);
            return (
              <li key={it.kind} className={cx("grid gap-3 p-3 md:grid-cols-[minmax(0,1.15fr)_minmax(0,1.6fr)_minmax(0,0.95fr)] md:items-center", !it.enabled && "bg-surface-sunken/60")}>
                <label className="flex min-h-10 items-start gap-3">
                  <input type="checkbox" className="mt-1 size-4 accent-[var(--color-accent)]" checked={it.enabled}
                    onChange={() => setItem(i, { enabled: !it.enabled })} aria-describedby={`${it.kind}-who`} />
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
                      {info.label}
                      {it.source === "chosen" ? <Badge tone="accent">Changed</Badge> : <Badge>Default</Badge>}
                    </span>
                    <span id={`${it.kind}-who`} className="block text-xs text-ink-muted">{info.who} · {info.when}</span>
                  </span>
                </label>
                <fieldset className="flex flex-wrap gap-1.5" disabled={!it.enabled}>
                  <legend className="sr-only">{info.label}: channels</legend>
                  {CHANNELS.map((c) => {
                    const on = it.channels.includes(c);
                    return (
                      <label key={c} className={cx("inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-md border px-2 text-sm md:min-h-9",
                        on ? "border-accent bg-accent-soft text-accent-strong" : "border-line text-ink-muted hover:border-line-strong",
                        !it.enabled && "cursor-not-allowed opacity-60")}>
                        <input type="checkbox" className="size-4 accent-[var(--color-accent)]" checked={on}
                          onChange={() => setItem(i, { channels: toggleChannel(it.channels, c) })} />
                        {CHANNEL_LABEL[c]}
                      </label>
                    );
                  })}
                </fieldset>
                <div id={fe.id(it.kind)} tabIndex={-1} className="outline-none" onBlur={() => fe.touch(it.kind)}>
                  <ScheduleInput pref={it} invalid={!!err} onChange={(s) => setItem(i, { schedule: s })} />
                  {err && <p role="alert" className="mt-1 text-xs text-danger">{err}</p>}
                </div>
              </li>
            );
          })}
        </ul>

        <div className="grid gap-4 md:grid-cols-2">
          <fieldset className="rounded-md border border-line p-3">
            <legend className="px-1 text-sm font-medium text-ink">Quiet hours</legend>
            <label className="flex min-h-10 items-center gap-3 text-sm text-ink">
              <input type="checkbox" className="size-4 accent-[var(--color-accent)]" checked={form.quiet.on}
                onChange={() => { setForm({ ...form, quiet: { ...form.quiet, on: !form.quiet.on } }); setStatus(""); }} />
              Hold my email during quiet hours
            </label>
            <div className="mt-2 flex items-center gap-2">
              <Input id={fe.id("quiet")} type="time" aria-label="Quiet hours start" className="w-32" onBlur={() => fe.touch("quiet")} value={form.quiet.start} disabled={!form.quiet.on}
                aria-invalid={!!fe.errorFor("quiet") || undefined} onChange={(e) => setForm({ ...form, quiet: { ...form.quiet, start: e.target.value } })} />
              <span className="text-sm text-ink-muted">to</span>
              <Input type="time" aria-label="Quiet hours end" className="w-32" value={form.quiet.end} disabled={!form.quiet.on}
                onBlur={() => fe.touch("quiet")} aria-invalid={!!fe.errorFor("quiet") || undefined} onChange={(e) => setForm({ ...form, quiet: { ...form.quiet, end: e.target.value } })} />
            </div>
            {fe.errorFor("quiet") && <p role="alert" className="mt-1 text-xs text-danger">{fe.errorFor("quiet")}</p>}
            <p className="mt-2 text-xs text-ink-faint">Held messages arrive as one digest when quiet hours end. Critical faults always come through. In-app stays silent anyway.</p>
          </fieldset>
          <fieldset className="rounded-md border border-line p-3">
            <legend className="px-1 text-sm font-medium text-ink">Time zone</legend>
            <Input id={fe.id("tz")} aria-label="Time zone" value={form.tz} onBlur={() => fe.touch("tz")} aria-invalid={!!fe.errorFor("tz") || undefined} placeholder="Europe/Berlin"
              onChange={(e) => { setForm({ ...form, tz: e.target.value }); setStatus(""); setSaved(false); }} />
            {fe.errorFor("tz") && <p role="alert" className="mt-1 text-xs text-danger">{fe.errorFor("tz")}</p>}
            <p className="mt-2 text-xs text-ink-faint">Daily and weekly times and quiet hours use this zone. End-of-shift reports follow the line calendar.</p>
            <p className="mt-2 text-xs text-ink-faint">More than 5 alerts in an hour arrive as one digest instead.</p>
          </fieldset>
        </div>

        {missing.length > 0 && (
          <p role="note" className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">
            {missing.map((c) => CHANNEL_LABEL[c]).join(" and ")} {missing.length === 1 ? "is" : "are"} not set up for your company yet. An owner or admin can add {missing.length === 1 ? "it" : "them"} under Company channels; until then those messages are logged as failed.
          </p>
        )}

        <SavedNotice show={saved && !dirty} what="Notifications" />
        {status && <p role="status" className="text-sm text-ink-muted">{status}</p>}
        <SaveBar busy={busy} dirty={dirty} label="Save notifications">
          <Button type="button" variant="ghost" onClick={() => void reset()} disabled={busy}>Reset to defaults</Button>
        </SaveBar>
      </Form>
    </Card>
  );
}
