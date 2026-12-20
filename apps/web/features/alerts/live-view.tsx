"use client";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Select, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { actOnLiveAlert, getLiveAlerts, getLiveWeekly, restartSampleFiller } from "./live-api";
import { SNOOZE_CHOICES, STATE_LABEL, countLabel, departmentNote, needsAction, ordered, whyLine } from "./live-logic";
import { listLineChoices } from "./quality-api";
import type { LiveAlert, LiveAlertAction } from "./live-types";

const LINK = "text-sm font-medium text-accent underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-accent";

/** Live alerts for one line: only what is routed to me, one per cause per hour, each with its reason and its source.
 *  Acknowledge, snooze or 'not useful'; resolved is decided by the line, not by a click. */
export function LiveAlertsPanel() {
  const lines = useLoad(listLineChoices, []);
  const [picked, setPicked] = useState("");
  const lineId = picked || lines.data?.[0]?.id || "";
  const live = useLoad(() => (lineId ? getLiveAlerts(lineId) : Promise.resolve(null)), [lineId]);
  const weekly = useLoad(getLiveWeekly, [live.data?.alerts.length]);
  const [busy, setBusy] = useState(false);
  const [actErr, setActErr] = useState<unknown>(null);

  async function act(a: LiveAlert, action: LiveAlertAction, hours?: number) {
    setBusy(true); setActErr(null);
    try { await actOnLiveAlert(lineId, a.id, action, hours); live.reload(); weekly.reload(); } catch (e) { setActErr(e); } finally { setBusy(false); }
  }

  const d = live.data;
  const items = d ? ordered(d.alerts) : [];
  return (
    <Card aria-label="Live alerts" className="mb-4">
      <CardHeader title="Live alerts for your shift" subtitle="Only what reached you: your department, your shift. One alert per cause per hour." />
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Line">
            <Select aria-label="Line" value={lineId} onChange={(e) => setPicked(e.target.value)}>
              {(lines.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </Field>
          {d?.sample && (
            <>
              <Badge tone="info">Sample data</Badge>
              <Button onClick={() => { restartSampleFiller(); live.reload(); }}>Restart the sample Filler</Button>
            </>
          )}
        </div>
        {live.error != null && <ErrorNotice error={live.error} />}
        {actErr != null && <ErrorNotice error={actErr} />}
        {d == null && live.error == null && <Skeleton className="h-20" />}
        {d && departmentNote(d.nobody_on_shift) && <p role="status" className="text-sm text-ink-muted">{departmentNote(d.nobody_on_shift)}</p>}
        {d && items.length === 0 && <EmptyState title="Nothing needs a look" body={d.quiet_note} />}
        <ul className="space-y-3">
          {items.map((a) => (
            <li key={a.id}>
              <section aria-label={a.title} className="rounded-md border border-line p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold text-ink">{a.title}</h3>
                  <Badge tone={a.state === "open" ? "danger" : a.state === "acknowledged" ? "accent" : "success"}>{STATE_LABEL[a.state]}</Badge>
                  {countLabel(a) && <Badge>{countLabel(a)}</Badge>}
                </div>
                <p className="mt-1 text-sm text-ink-muted">{a.why}</p>
                <p className="mt-1 text-xs text-ink-muted" aria-label="Why this fired">
                  {whyLine(a)}. Source: {a.source} ({a.source_id}). Sent to {a.sent_to.join(", ") || "nobody on shift"}.
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {needsAction(a) && <Button variant="primary" disabled={busy} onClick={() => void act(a, "acknowledge")}>Acknowledge</Button>}
                  {a.state !== "resolved" && SNOOZE_CHOICES.map((c) => (
                    <Button key={c.hours} disabled={busy} onClick={() => void act(a, "snooze", c.hours)}>Snooze {c.label}</Button>
                  ))}
                  <Button variant="ghost" disabled={busy} onClick={() => void act(a, "not_useful")}>Not useful</Button>
                  <Link className={LINK} href={a.link}>See the source</Link>
                </div>
              </section>
            </li>
          ))}
        </ul>
        {weekly.data && <p className="text-sm text-ink-muted" aria-label="Your week">{weekly.data.line}</p>}
      </div>
    </Card>
  );
}
