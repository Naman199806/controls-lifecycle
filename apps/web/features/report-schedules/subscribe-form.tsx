"use client";
/** Subscribe to a pack: which channel, which day, what time, in which time zone. One form for a person's own subscription and,
 *  for admins, a default per role (the same fields). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Form, FormField, SaveBar, UnsavedGuard, useForm, type Schema } from "@/components/form";
import { Input, Select } from "@/components/ui/primitives";
import { CHANNEL_LABEL, WEEKDAYS, channelWarning, isTime, timeZones, toSubscription } from "./logic";
import type { Channel, NewSubscription, PackInfo } from "./types";

interface Values extends Record<string, string> { role: string; pack: string; channel: string; weekday: string; month_day: string; time: string; tz: string }

const SCHEMA: Schema<Values> = {
  time: { label: "Time", required: true, rules: [(v) => (isTime(v) ? null : "Use a 24 hour time like 07:00")] },
  tz: { label: "Time zone", required: true },
};

export interface SubscribeFormProps {
  packs: PackInfo[];
  channels: Record<Channel, boolean>;
  tz: string;
  /** Admin default per role: shows a role picker and calls ``onSave`` with the role as well. */
  roles?: string[];
  pack?: string;
  label?: string;
  onPack?: (key: string) => void;
  onSave: (body: NewSubscription, role: string) => Promise<void>;
}

export function SubscribeForm({ packs, channels, tz, roles, pack, label = "Subscribe", onPack, onSave }: SubscribeFormProps) {
  const open = packs.filter((p) => p.allowed);
  const first = open.find((p) => p.key === pack) ?? open[0];
  const form = useForm<Values>(roles ? "report-default" : "report-subscribe", SCHEMA, {
    role: roles ? "*" : "", pack: first?.key ?? "", channel: "email", weekday: String(first?.default_weekday ?? 0),
    month_day: String(first?.default_month_day ?? 1), time: first?.default_time ?? "07:00", tz,
  });
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const chosen = open.find((p) => p.key === form.values.pack) ?? first;
  if (!chosen) return <p className="text-sm text-ink-muted">None of these reports is open to your role yet. Ask a plant admin.</p>;
  const warn = channelWarning(form.values.channel as Channel);
  const save = form.handleSubmit(async (v) => {
    setBusy(true); setErr(null);
    try { await onSave(toSubscription(chosen, v), v.role); form.markSaved(); } catch (x) { setErr(x); } finally { setBusy(false); }
  });
  const f = form.fieldId;
  return (
    <Form onSubmit={save} summary={form.summary} summaryRef={form.summaryRef} label={label}>
      <UnsavedGuard dirty={form.dirty} />
      {roles && (
        <FormField id={f("role")} label="For"><Select {...form.bind("role")}>
          <option value="*">Everyone</option>{roles.map((r) => <option key={r} value={r}>{r.replace(/_/g, " ")}</option>)}
        </Select></FormField>
      )}
      <FormField id={f("pack")} label="Report" required>
        <Select value={form.values.pack} onChange={(e) => { form.set("pack", e.target.value); onPack?.(e.target.value); }}>
          {open.map((p) => <option key={p.key} value={p.key}>{p.title}</option>)}
        </Select>
      </FormField>
      <p className="-mt-2 text-xs text-ink-muted">{chosen.description}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField id={f("channel")} label="Send it to" required>
          <Select {...form.bind("channel")}>
            {(["email", "teams", "slack"] as Channel[]).map((c) => <option key={c} value={c}>{CHANNEL_LABEL[c]}{channels[c] ? "" : " (not turned on yet)"}</option>)}
          </Select>
        </FormField>
        {chosen.cadence === "weekly" ? (
          <FormField id={f("weekday")} label="Day" required><Select {...form.bind("weekday")}>{WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}</Select></FormField>
        ) : (
          <FormField id={f("month_day")} label="Day of the month" required><Select {...form.bind("month_day")}>{Array.from({ length: 28 }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}</Select></FormField>
        )}
        <FormField id={f("time")} label="Time" required error={form.errorFor("time")}><Input type="time" {...form.bind("time")} /></FormField>
        <FormField id={f("tz")} label="Time zone" required error={form.errorFor("tz")}>
          <Select {...form.bind("tz")}>{timeZones(tz).map((z) => <option key={z} value={z}>{z}</option>)}</Select>
        </FormField>
      </div>
      {!channels[form.values.channel as Channel] && <p className="text-xs text-ink-muted">A plant admin has not turned this channel on, so nothing is sent yet. It goes out once it is on.</p>}
      {warn && <p role="note" className="text-xs text-warning">{warn}</p>}
      {err != null && <ErrorNotice error={err} />}
      <SaveBar busy={busy} label={label} />
    </Form>
  );
}
