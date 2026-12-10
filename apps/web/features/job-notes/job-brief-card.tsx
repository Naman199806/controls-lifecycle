"use client";
/** Job brief (brief 155): at most five lines before the job, each citing the records it rests on. The records are
 *  picked by a fixed rule on the server; AI only writes some sentences (labelled), the safety line is fixed text and,
 *  in Spanish, shows its English source too. No record, no line. Read-only toward the plant. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Skeleton, cx } from "@/components/ui/primitives";
import { useLocale } from "@/lib/i18n/use-locale";
import { getJobBrief } from "./api";
import { citedRecords, recordChip } from "./logic";
import { jt } from "./messages";
import type { JobBrief, JobBriefLine } from "./types";

function Line({ brief, line, locale }: { brief: JobBrief; line: JobBriefLine; locale: "en" | "es" }) {
  const safety = line.slot === "safety";
  return (
    <li className={cx("px-4 py-3", safety && "border-l-4 border-danger bg-danger-soft")}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{line.slot_label}</h3>
        <span className={cx("text-[11px]", line.origin === "ai" ? "text-info" : "text-ink-faint")}>
          {jt(locale, line.origin === "ai" ? "brief.ai" : "brief.rules")}
        </span>
      </div>
      <p className="mt-1 text-sm leading-6 text-ink">{line.text}</p>
      {line.source_text && (
        <p className="mt-1 text-xs text-ink-muted"><span className="font-medium">{jt(locale, "brief.english")}: </span>{line.source_text}</p>
      )}
      <div className="mt-2 flex flex-wrap gap-1.5" aria-label={jt(locale, "brief.sources")}>
        {citedRecords(brief, line).map((r, i) => (
          <Link key={`${r.ref}-${i}`} href={r.href} title={r.title}
            className="inline-flex min-h-[32px] max-w-full items-center gap-1 rounded-md border border-line bg-surface px-2 text-xs text-ink-muted hover:border-line-strong hover:text-ink focus-visible:outline-2 focus-visible:outline-accent">
            <span className="font-medium text-ink">{recordChip(r, locale)}</span>
            <span className="truncate">{r.title}</span>
          </Link>
        ))}
      </div>
    </li>
  );
}

export function JobBriefCard({ incidentId, workOrderId }: { incidentId?: string; workOrderId?: string }) {
  const { locale } = useLocale();
  const [reloads, setReloads] = useState(0);
  const key = `${incidentId ?? ""}|${workOrderId ?? ""}|${locale}|${reloads}`;
  const [got, setGot] = useState<{ key: string; brief: JobBrief | null; error: unknown } | null>(null);

  useEffect(() => {
    let live = true;
    getJobBrief({ incidentId, workOrderId }, locale).then(
      (b) => { if (live) setGot({ key, brief: b, error: null }); },
      (e: unknown) => { if (live) setGot({ key, brief: null, error: e }); });
    return () => { live = false; };
  }, [key, incidentId, workOrderId, locale]);

  const loading = got?.key !== key;
  const brief = got?.brief ?? null;
  const error = loading ? null : got?.error ?? null;
  const load = () => setReloads((n) => n + 1);

  return (
    <Card aria-label={jt(locale, "brief.title")}>
      <CardHeader title={jt(locale, "brief.title")} subtitle={jt(locale, "brief.subtitle")}
        actions={error != null ? <Button size="sm" onClick={load}>{jt(locale, "brief.reload")}</Button> : undefined} />
      {loading && !brief ? (
        <div className="space-y-3 px-4 py-3" aria-busy="true">
          {[0, 1, 2].map((i) => <div key={i} className="space-y-1.5"><Skeleton className="h-3 w-32" /><Skeleton className="h-4 w-full" /></div>)}
        </div>
      ) : error != null ? (
        <div className="px-4 py-3"><ErrorNotice error={error} /></div>
      ) : brief && brief.lines.length ? (
        <>
          <ol className="divide-y divide-line">
            {brief.lines.map((l) => <Line key={l.slot} brief={brief} line={l} locale={locale} />)}
          </ol>
          <p className="border-t border-line px-4 py-2 text-[11px] text-ink-faint">
            <Badge tone="neutral">{brief.rule}</Badge> <span className="ml-1">{brief.label}</span>
            {brief.message && <span className="block pt-1">{brief.message}</span>}
          </p>
        </>
      ) : (
        <div className="px-4 py-3">
          <EmptyState title={jt(locale, "brief.empty.title")} body={jt(locale, "brief.empty.body")} />
        </div>
      )}
    </Card>
  );
}
