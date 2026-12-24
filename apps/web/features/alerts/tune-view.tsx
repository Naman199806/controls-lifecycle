"use client";
import Link from "next/link";
import { useState } from "react";
import { Form, FormField, SaveBar, SavedNotice, UnsavedGuard, useFieldErrors } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { useUndo } from "@/features/undo";
import { createMute, endMute, getLineSettings, listLineChoices, listMutes, muteAudit, saveLineSettings } from "./quality-api";
import { settingsErrors, settingsOrder } from "./settings-errors";
import { KINDS, KIND_LABEL, KIND_UNIT, MUTE_HOURS, muteHoursLabel, untilLabel, validateMute, windowLabel } from "./quality-logic";
import type { AlertKind, LineSettingsBody, QuietWindow } from "./quality-types";
import { Needs } from "@/features/write-access/needs";

function offsetFromBrowser(): number { return -new Date().getTimezoneOffset(); }

function MuteCard({ lineId, onChanged }: { lineId: string; onChanged: () => void }) {
  const mutes = useLoad(() => listMutes(lineId), [lineId]);
  const audit = useLoad(() => muteAudit(lineId), [lineId]);
  const [kind, setKind] = useState<AlertKind | "">("");
  const [reason, setReason] = useState("");
  const [hours, setHours] = useState<number>(2);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const undoable = useUndo();
  const problem = validateMute({ reason, hours });
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setErr(null);
    try { await fn(); mutes.reload(); audit.reload(); onChanged(); } catch (e) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <Card aria-label="Mute a rule" className="space-y-3 px-4 py-3">
      <CardHeader title="Mute for a while" subtitle="Silences new alerts for a set time. The rule still shows as muted here and on the health page, and every mute is written to the audit." />
      <div className="grid gap-2 sm:grid-cols-4">
        <Field label="Rule">
          <Select aria-label="Mute rule" value={kind} onChange={(e) => setKind(e.target.value as AlertKind | "")}>
            <option value="">All rules on this line</option>
            {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </Select>
        </Field>
        <Field label="For">
          <Select aria-label="Mute for" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {MUTE_HOURS.map((h) => <option key={h} value={h}>{muteHoursLabel(h)}</option>)}
          </Select>
        </Field>
        <div className="sm:col-span-2">
          <Field label="Why (required)">
            <Input aria-label="Mute reason" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="Sensor swap in progress" />
          </Field>
        </div>
      </div>
      {err != null && <ErrorNotice error={err} />}
      <Button variant="primary" className="min-h-10" disabled={busy || problem != null}
        onClick={() => run(async () => {
          const made = await createMute({ line_id: lineId, kind: kind || null, reason, hours });
          // Muting acts at once; Undo ends that same mute on the server.
          undoable(`Muted ${made.label}.`, async () => { await endMute(made.id); mutes.reload(); audit.reload(); onChanged(); });
        })}>Mute</Button>
      {reason !== "" && problem && <p role="alert" className="text-sm text-danger">{problem}</p>}
      <div aria-label="Muted now" className="space-y-1">
        <h3 className="text-sm font-semibold text-ink">Muted now</h3>
        {mutes.data && mutes.data.length === 0 && <p className="text-sm text-ink-muted">Nothing is muted on this line.</p>}
        {mutes.data?.map((m) => (
          <div key={m.id} className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone="info">Muted</Badge>
            <span className="text-ink">{m.label} until {untilLabel(m.muted_until)}</span>
            <span className="text-ink-muted">Why: {m.reason}</span>
            <Button variant="ghost" disabled={busy} className="min-h-10" aria-label={`Un-mute ${m.label}`} onClick={() => run(() => endMute(m.id))}>Un-mute</Button>
          </div>
        ))}
      </div>
      <div aria-label="Mute history" className="space-y-1">
        <h3 className="text-sm font-semibold text-ink">Mute history</h3>
        {audit.data && audit.data.length === 0 && <p className="text-sm text-ink-muted">No mutes yet.</p>}
        {audit.data?.map((a) => (
          <p key={a.id} className="text-xs text-ink-muted">
            {a.at.slice(0, 16).replace("T", " ")} UTC · {a.action === "mute" ? "Muted" : "Un-muted"} {a.kind ? KIND_LABEL[a.kind] ?? a.kind : "all rules"} · {a.actor} · {a.reason}
          </p>
        ))}
      </div>
    </Card>
  );
}

/** /alerts/settings: tune one line's alerts: thresholds, quiet hours by shift, grouping, chattering limit, manager escalation, mutes. */
export function TuneView({ initialKind, initialLine }: { initialKind: string | null; initialLine: string | null }) {
  const lines = useLoad(listLineChoices, []);
  const [picked, setPicked] = useState(initialLine ?? "");
  const current = picked || lines.data?.[0]?.id || "";
  const loaded = useLoad(async () => (current ? getLineSettings(current) : null), [current]);
  const [edit, setEdit] = useState<LineSettingsBody | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const body: LineSettingsBody | null = edit ?? (loaded.data ? {
    dedupe_window_minutes: loaded.data.dedupe_window_minutes, chatter_limit_per_hour: loaded.data.chatter_limit_per_hour,
    manager_escalate_minutes: loaded.data.manager_escalate_minutes, utc_offset_minutes: loaded.data.utc_offset_minutes,
    thresholds: loaded.data.thresholds, quiet_windows: loaded.data.quiet_windows } : null);
  const errors = body ? settingsErrors(body) : {};
  const fe = useFieldErrors("line-settings", errors, body ? settingsOrder(body) : []);
  const set = (p: Partial<LineSettingsBody>) => { if (body) { setEdit({ ...body, ...p }); setSaved(false); } };
  const setWindow = (i: number, w: Partial<QuietWindow>) => body && set({ quiet_windows: body.quiet_windows.map((x, j) => (j === i ? { ...x, ...w } : x)) });
  async function save() {
    if (!body) return;
    setBusy(true); setErr(null); setSaved(false);
    try { await saveLineSettings(current, { ...body, utc_offset_minutes: offsetFromBrowser() }); setEdit(null); loaded.reload(); fe.reset(); setSaved(true); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="Tune alerts" description="Set when a line should alert, when it stays quiet, and how repeats are grouped."
        actions={<Link className="text-sm font-medium text-accent underline-offset-2 hover:underline" href="/alerts/health">Alert health</Link>} />
      {lines.error != null && <ErrorNotice error={lines.error} />}
      {lines.data && lines.data.length === 0 && <EmptyState title="No lines yet" body="Add a line, then tune when it alerts." />}
      {lines.data && lines.data.length > 0 && (
        <Field label="Line">
          <Select aria-label="Line" value={current} onChange={(e) => { setPicked(e.target.value); setEdit(null); setSaved(false); fe.reset(); }}>
            {lines.data.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </Select>
        </Field>
      )}
      {initialKind && <p role="status" className="rounded-md bg-info-soft px-3 py-2 text-sm text-info">Tuning: {KIND_LABEL[initialKind]}. Change its threshold below.</p>}
      {loaded.error != null && <ErrorNotice error={loaded.error} />}
      {body && (
        <Needs action="plant_settings.lines" block><Form label="Line settings" onSubmit={fe.handleSubmit(save)} summary={fe.summary} summaryRef={fe.summaryRef} className="space-y-4">
          <UnsavedGuard dirty={edit != null} />
          <Card aria-label="Thresholds" className="space-y-2 px-4 py-3">
            <CardHeader title="Thresholds for this line" subtitle="The owner is alerted at these numbers. A person's own saved rule still wins. Leave blank for the role default." />
            <div className="grid gap-2 sm:grid-cols-2">
              {KINDS.filter((k) => k !== "critical_spare_below_min").map((k) => (
                <FormField key={k} id={fe.id(`threshold-${k}`)} label={`${KIND_LABEL[k]} (${KIND_UNIT[k]})${k === initialKind ? " · tuning this" : ""}`} error={fe.errorFor(`threshold-${k}`)}>
                  <Input aria-label={`${KIND_LABEL[k]} threshold`} type="number" inputMode="decimal" min={0} value={body.thresholds[k] ?? ""} onBlur={() => fe.touch(`threshold-${k}`)}
                    onChange={(e) => { const t = { ...body.thresholds }; if (e.target.value === "") delete t[k]; else t[k] = Number(e.target.value); set({ thresholds: t }); }} />
                </FormField>
              ))}
            </div>
          </Card>
          <Card aria-label="Quiet hours" className="space-y-2 px-4 py-3">
            <CardHeader title="Quiet hours by shift" subtitle="No new alerts in these windows. If it still holds when the window ends, it goes out then. Times are this device's local time." />
            {body.quiet_windows.length === 0 && <p className="text-sm text-ink-muted">No quiet hours on this line.</p>}
            {body.quiet_windows.map((w, i) => (
              <div key={i} className="grid items-end gap-2 sm:grid-cols-4">
                <FormField id={fe.id(`window-${i}`)} label="Shift" required error={fe.errorFor(`window-${i}`)}><Input aria-label={`Quiet shift ${i + 1}`} value={w.shift} maxLength={40} onBlur={() => fe.touch(`window-${i}`)} onChange={(e) => setWindow(i, { shift: e.target.value })} /></FormField>
                <FormField id={`${fe.id(`window-${i}`)}-from`} label="From" required><Input aria-label={`Quiet from ${i + 1}`} type="time" value={w.start} onBlur={() => fe.touch(`window-${i}`)} onChange={(e) => setWindow(i, { start: e.target.value })} /></FormField>
                <FormField id={`${fe.id(`window-${i}`)}-until`} label="Until" required><Input aria-label={`Quiet until ${i + 1}`} type="time" value={w.end} onBlur={() => fe.touch(`window-${i}`)} onChange={(e) => setWindow(i, { end: e.target.value })} /></FormField>
                <Button type="button" variant="ghost" className="min-h-10" onClick={() => set({ quiet_windows: body.quiet_windows.filter((_, j) => j !== i) })}>Remove</Button>
                <p className="text-xs text-ink-faint sm:col-span-4">{windowLabel(w)}</p>
              </div>
            ))}
            {body.quiet_windows.length < 6 && (
              <Button type="button" variant="secondary" className="min-h-10" onClick={() => set({ quiet_windows: [...body.quiet_windows, { shift: "Night", start: "22:00", end: "06:00" }] })}>Add a quiet window</Button>
            )}
          </Card>
          <Card aria-label="Grouping and escalation" className="space-y-2 px-4 py-3">
            <CardHeader title="Grouping and escalation" subtitle="The same rule on the same line within the window is one alert with a count." />
            <div className="grid gap-2 sm:grid-cols-3">
              <FormField id={fe.id("dedupe")} label="Group repeats within (min)" required error={fe.errorFor("dedupe")}><Input aria-label="Group repeats within" type="number" min={1} max={1440} value={body.dedupe_window_minutes} onBlur={() => fe.touch("dedupe")}
                onChange={(e) => set({ dedupe_window_minutes: Number(e.target.value) })} /></FormField>
              <FormField id={fe.id("chatter")} label="Chattering above (fires per hour)" required error={fe.errorFor("chatter")}><Input aria-label="Chattering limit" type="number" min={1} max={600} value={body.chatter_limit_per_hour} onBlur={() => fe.touch("chatter")}
                onChange={(e) => set({ chatter_limit_per_hour: Number(e.target.value) })} /></FormField>
              <FormField id={fe.id("escalate")} label="Tell the owner's manager after (min)" required error={fe.errorFor("escalate")}><Input aria-label="Manager escalation" type="number" min={1} max={10080} value={body.manager_escalate_minutes} onBlur={() => fe.touch("escalate")}
                onChange={(e) => set({ manager_escalate_minutes: Number(e.target.value) })} /></FormField>
            </div>
            <p className="text-xs text-ink-faint">An alert nobody acknowledges goes to the owner&apos;s manager once. An acknowledged, resolved or muted alert never does.</p>
          </Card>
          {err != null && <ErrorNotice error={err} />}
          <SavedNotice show={saved} what="Line settings" />
          <SaveBar busy={busy} dirty={edit != null} label="Save line settings" />
          <p className="text-xs text-ink-faint">{loaded.data?.source}</p>
        </Form></Needs>
      )}
      {current && <MuteCard lineId={current} onChanged={() => undefined} />}
    </div>
  );
}
