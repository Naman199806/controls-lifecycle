"use client";
/**
 * "Last time" (brief 242): up to 3 past fixes for the fault this page is about, each with what was done, parts, time to fix,
 * who fixed it, why it matched and a link to the original ticket. The match is a fixed rule (same machine and code, then same
 * model and code, then same alarm text); no model finds or ranks anything. "Explain in plain words" asks the AI to put the shown
 * fixes into a few cited lines: it explains, it never says which cause it is or that a part is right.
 * Mount it on a ticket, a stop, an alarm or a machine page with whatever the page knows; the server fills in the rest.
 */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, CardHeader, cx } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { useLoad } from "@/features/plants/use-load";
import { explainFixes, getLastTime } from "./api";
import { dayText, minutesText, partsText } from "./logic";
import type { Explained, LastTime, PastFix, Subject } from "./types";

const RULE_TONE = { machine_code: "success", model_code: "info", alarm_text: "neutral" } as const;

function FixCard({ f, label }: { f: PastFix; label: string }) {
  const mins = minutesText(f.minutes);
  return (
    <li data-testid="last-time-fix" className="rounded-md border border-line bg-surface p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={RULE_TONE[f.rule]}>{f.why}</Badge>
        <span className="text-xs text-ink-muted" aria-label={`Fix ${label}`}>{label}</span>
      </div>
      {f.cause && <p className="mt-2 text-sm text-ink"><span className="font-medium">Cause:</span> {f.cause}</p>}
      <p className="mt-1 text-sm text-ink"><span className="font-medium">What fixed it:</span> {f.fix_text || "Not written"}</p>
      <dl className="mt-2 grid gap-x-6 gap-y-1 text-xs text-ink-muted sm:grid-cols-3">
        <div><dt className="inline font-medium text-ink">Parts: </dt><dd className="inline">{partsText(f.parts)}</dd></div>
        <div><dt className="inline font-medium text-ink">Time to fix: </dt><dd className="inline">{mins ?? "Not written"}</dd></div>
        <div><dt className="inline font-medium text-ink">Fixed by: </dt><dd className="inline">{f.fixed_by}, {dayText(f.fixed_at)}</dd></div>
      </dl>
      <Link href={f.href} className="mt-2 inline-block text-xs font-medium text-accent underline">Open the original ticket #{f.ticket_number}</Link>
    </li>
  );
}

function Explain({ s, last }: { s: Subject; last: LastTime }) {
  const [state, setState] = useState<{ busy: boolean; out: Explained | null; error: unknown }>({ busy: false, out: null, error: null });
  const label = (id: string) => `F${last.items.findIndex((f) => f.id === id) + 1}`;
  async function run() {
    setState({ busy: true, out: null, error: null });
    try { setState({ busy: false, out: await explainFixes(s, last), error: null }); } catch (error) { setState({ busy: false, out: null, error }); }
  }
  const { out } = state;
  return (
    <div className="mt-3 border-t border-line pt-3">
      <Button size="sm" onClick={run} disabled={state.busy}>{state.busy ? "Explaining…" : out ? "Explain again" : "Explain in plain words"}</Button>
      {state.error != null && <ErrorNotice error={state.error} className="mt-2" />}
      {out && out.lines.length > 0 && (
        <div data-testid="last-time-explained" className="mt-2">
          <p className="text-xs text-ink-muted">{out.label}</p>
          <ul className="mt-1 space-y-1 text-sm text-ink">
            {out.lines.map((ln, i) => <li key={i}>{ln.text} <span className="text-xs text-ink-muted">[{ln.cites.map(label).join(", ")}]</span></li>)}
          </ul>
        </div>
      )}
      {out && out.lines.length === 0 && <p role="status" className="mt-2 text-xs text-ink-muted">{out.message ?? "The AI had nothing to add that the fixes above do not already say."}</p>}
    </div>
  );
}

export function LastTimePanel({ ticketId, machineId, faultCode, alarmText, className }: Subject & { className?: string }) {
  const s: Subject = { ticketId, machineId, faultCode, alarmText };
  const load = useLoad(() => getLastTime(s), [ticketId, machineId, faultCode, alarmText]);
  const what = load.data?.fault_code || load.data?.alarm_text || faultCode || alarmText;
  return (
    <Card className={cx(className)} data-testid="last-time-panel" aria-label="Last time this happened">
      <CardHeader title="Last time this happened" subtitle={what ? `Past fixes for ${what}, written by the people who closed them` : "Past fixes, written by the people who closed them"} />
      <div className="p-4">
        {load.error != null ? <ErrorNotice error={load.error} />
          : !load.data ? <p role="status" className="text-sm text-ink-muted">Looking for past fixes…</p>
          : load.data.items.length === 0 ? (
            <p data-testid="last-time-empty" className="text-sm text-ink-muted">
              No past fix on record for this fault yet. When a ticket for it closes as fixed, the cause, the fix and the parts written then show up here next time.
            </p>
          ) : (
            <>
              <ul className="space-y-3" aria-label="Past fixes">
                {load.data.items.map((f, i) => <FixCard key={f.id} f={f} label={`F${i + 1}`} />)}
              </ul>
              <Explain s={s} last={load.data} />
            </>
          )}
      </div>
    </Card>
  );
}
