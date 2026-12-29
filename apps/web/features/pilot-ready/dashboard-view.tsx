"use client";
/** Pilot dashboard (brief 243): every line with its pilot-ready status, days since the first data and the first verified
 *  win; pick a line to see its six checklist rules (pass or fail, the number, the fix). Used by us and the plant. */
import { DowntimeSource } from "@/components/metric/downtime-source";
import { minutesText } from "@/features/metric-source/format";
import { useT } from "@/lib/i18n/use-locale";
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, PageHeader, Stat } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { ImportMapping } from "./import-mapping";
import { getChecklist, getDashboard, lockBaseline } from "./api";
import { STATUS_LABEL, STATUS_TONE, daysLabel, fixHref, summaryLine } from "./logic";
import type { DashboardLine, PilotReady } from "./types";
import { Needs } from "@/features/write-access/needs";

function Checklist({ lineId }: { lineId: string }) {
  const { data, error, reload } = useLoad(() => getChecklist(lineId), [lineId]);
  const [busy, setBusy] = useState(false);
  const [lockError, setLockError] = useState<unknown>(null);
  const { t } = useT();
  if (error) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={6} />;
  const p: PilotReady = data;
  async function lock() {
    setBusy(true); setLockError(null);
    try { await lockBaseline(lineId); reload(); } catch (e) { setLockError(e); } finally { setBusy(false); }
  }
  return (
    <Card aria-label={`Checklist for ${p.line}`} data-testid="pilot-ready-checklist">
      <CardHeader title={`${p.line}: ${p.passed} of ${p.total} ready`} subtitle={p.source}
        actions={<Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge>} />
      {lockError != null && <div className="px-4 pt-3"><ErrorNotice error={lockError} /></div>}
      {p.downtime && (
        <div className="px-4 pt-3" data-testid="pilot-ready-downtime">
          <p className="text-sm text-ink">{t("downtime.period", { minutes: minutesText(p.downtime.minutes), stops: p.downtime.stops })}</p>
          <DowntimeSource down={p.downtime} sourceLine={p.line_id} />
        </div>
      )}
      <ul className="divide-y divide-line">
        {p.items.map((i) => (
          <li key={i.key} data-item={i.key} data-passed={i.passed} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0 space-y-1">
              <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
                {i.title}<Badge tone={i.passed ? "success" : "danger"}>{i.passed ? "Pass" : "Fail"}</Badge>
              </p>
              <p className="text-sm text-ink" data-testid={`number-${i.key}`}>{i.number}</p>
              <p className="text-xs text-ink-faint">Rule: {i.rule}</p>
              {i.fix && <p className="text-sm text-ink"><span className="font-medium">Fix: </span>{i.fix}</p>}
            </div>
            {!i.passed && (i.fix_to === "baseline"
              ? <Needs action="plant_settings.edit"><Button size="sm" variant="primary" className="min-h-11 shrink-0 self-start md:min-h-0" disabled={busy} onClick={lock}>{busy ? "Locking…" : "Lock baseline"}</Button></Needs>
              : <ButtonLink href={fixHref(i, p.line_id)} size="sm" variant="primary" className="min-h-11 shrink-0 self-start md:min-h-0">Fix this</ButtonLink>)}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function longest(lines: DashboardLine[]): number | null {
  const d = lines.map((l) => l.days_since_first_data).filter((x): x is number => x != null);
  return d.length ? Math.max(...d) : null;
}

export function PilotDashboard() {
  const { data, error } = useLoad(getDashboard, []);
  const [picked, setPicked] = useState<string | null>(null);
  const open = picked ?? data?.lines[0]?.line_id ?? null;
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Data & setup" title="Pilot ready"
        description="Is each line's data good enough to trust? Six fixed rules, counted from the plant's own records."
        actions={<>
          <ButtonLink href="/go-live/pilot-ready/read-only" size="sm" variant="secondary">Read-only proof for IT</ButtonLink>
          <ButtonLink href="/go-live" size="sm" variant="secondary">Go-live checklist</ButtonLink>
        </>} />
      {error ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={4} /> : (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat label="Lines pilot ready" value={`${data.ready} of ${data.lines.length}`} hint={summaryLine(data.lines)} />
            <Stat label="Longest running" value={daysLabel(longest(data.lines))} />
            <Stat label="Verified wins" value={data.lines.filter((l) => l.first_win).length} hint="Lines with a first win a person confirmed" />
          </div>
          <Card aria-label="Lines">
            <CardHeader title="Lines" subtitle="Pick a line to see its checklist." />
            <ul className="divide-y divide-line" data-testid="pilot-lines">
              {data.lines.map((l) => (
                <li key={l.line_id} data-line={l.line} data-status={l.status} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 space-y-1">
                    <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
                      {l.plant} / {l.line}<Badge tone={STATUS_TONE[l.status]}>{STATUS_LABEL[l.status]}</Badge>
                      <span className="text-xs font-normal text-ink-muted">{l.passed} of {l.total} rules pass</span>
                    </p>
                    <p className="text-sm text-ink-muted">{daysLabel(l.days_since_first_data)}</p>
                    {l.first_win
                      ? <p className="text-sm text-ink"><span className="font-medium">First verified win: </span>{l.first_win}</p>
                      : <p className="text-sm text-ink-faint">No verified win yet.</p>}
                    {l.failing.length > 0 && <p className="text-xs text-ink-muted">To do: {l.failing.join("; ")}</p>}
                  </div>
                  <Button size="sm" variant={open === l.line_id ? "primary" : "secondary"} className="min-h-11 shrink-0 self-start md:min-h-0"
                    aria-pressed={open === l.line_id} onClick={() => setPicked(open === l.line_id ? "" : l.line_id)}>Checklist</Button>
                </li>
              ))}
              {!data.lines.length && <li className="px-4 py-3 text-sm text-ink-muted">No lines yet. <Link href="/lines" className="underline">Add a line</Link> first.</li>}
            </ul>
          </Card>
          {open && <Checklist key={open} lineId={open} />}
          <ImportMapping />
        </>
      )}
    </div>
  );
}
