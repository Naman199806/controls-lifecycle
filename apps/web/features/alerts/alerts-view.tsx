"use client";
import { useMemo, useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import {
  Badge, Button, ButtonLink, Card, CardHeader, EmptyState, PageHeader, Skeleton, Stat, StatusPill, cx,
} from "@/components/ui/primitives";
import type { JobState } from "@/lib/types";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { listAlerts, markAllRead, markRead, scanNow } from "./api";
import { DigestSettings } from "./digest-settings";
import { LiveAlertsPanel } from "./live-view";
import {
  FILTERS, alertHref, applyFilter, countAlerts, kindTone, lifecycleValue, markLocally, timeOf, trustLabel,
} from "./logic";
import { scenarioFrom } from "./mock";
import type { Alert, AlertFilter } from "./types";
import { PartChip } from "@/components/parts/part-chip";
import { MayRead } from "@/features/access/may-read";

/** /alerts: what changed in the installed base, newest first, with the weekly digest setting. */
export function AlertsView({ mock }: { mock?: string | null }) {
  const { t } = useT();
  const scenario = scenarioFrom(mock);
  const [filter, setFilter] = useState<AlertFilter>("all");
  const page = useLoad(() => listAlerts("all", undefined, scenario), [scenario]);
  // Reads done on this screen are applied over the loaded page, so the list and count update at once.
  const [localReads, setLocalReads] = useState<string[] | "all">([]);
  const [unreadAfter, setUnreadAfter] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);
  const [scanState, setScanState] = useState<JobState | null>(null);
  const [scanNote, setScanNote] = useState<string | null>(null);

  const items: Alert[] | null = page.data ? markLocally(page.data.items, localReads) : null;
  const unread = unreadAfter ?? page.data?.unread_count ?? null;

  const shown = items ? applyFilter(items, filter) : null;
  const counts = items ? countAlerts(items, unread ?? undefined) : null;

  const actions = (a: Alert) => {
    const href = alertHref(a);
    return (
      <span className="flex flex-wrap items-center gap-2">
        {href && <ButtonLink href={href} size="md" variant="ghost">{t("alerts.open")}</ButtonLink>}
        {!a.read && <Button size="md" onClick={() => void read([a.id])} disabled={busy}>{a.kind === "service_bulletin" ? t("alerts.acknowledge") : t("alerts.mark_read")}</Button>}
      </span>
    );
  };
  const columns = useMemo<Column<Alert>[]>(() => [
    { id: "when", header: "When", date: true, value: (a) => a.created_at, phone: 3, className: "whitespace-nowrap tabular-nums text-ink-muted", cell: (a) => timeOf(a.created_at) },
    { id: "kind", header: "Type", filter: "select", value: (a) => t(`alerts.kind.${a.kind}`), phone: 2, cell: (a) => <Badge tone={kindTone(a.kind)}>{t(`alerts.kind.${a.kind}`)}</Badge> },
    { id: "alert", header: "Alert", pinned: true, phone: 1, value: (a) => a.title, searchText: (a) => a.body ?? "", cell: (a) => <AlertBody a={a} />, card: (a) => <AlertBody a={a} /> },
    { id: "status", header: "Status", filter: "select", value: (a) => (a.read ? "Read" : t("alerts.unread")),
      cell: (a) => (a.read ? <span className="text-xs text-ink-muted">Read</span> : <span className="inline-flex items-center gap-1 text-xs font-medium text-accent-strong"><span aria-hidden className="size-2 rounded-full bg-accent" />{t("alerts.unread")}</span>) },
    { id: "actions", header: "", sortable: false, noExport: true, value: () => "", cell: actions, card: actions },
    // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [t, busy]);

  async function read(ids: string[] | "all") {
    setBusy(true); setActionError(null);
    try {
      const r = ids === "all" ? await markAllRead() : await markRead(ids);
      setLocalReads((cur) => (ids === "all" || cur === "all" ? "all" : [...cur, ...ids]));
      setUnreadAfter(r.unread);
    } catch (e) {
      setActionError(e);
    } finally {
      setBusy(false);
    }
  }

  async function scan() {
    // Show it started at once: queuing the job can take a moment on the live API (brief 112 audit).
    setActionError(null); setScanNote(null); setScanState("queued");
    try {
      const r = await scanNow({ onState: setScanState });
      setScanNote(r.baseline
        ? "First check done. From now on you get an alert when something changes."
        : r.alerts_created === 0 ? "Checked. Nothing new since the last check." : `Checked. ${r.alerts_created} new alert${r.alerts_created === 1 ? "" : "s"}.`);
      if (r.alerts_created > 0) { setUnreadAfter(null); page.reload(); }
    } catch (e) {
      setActionError(e);
      setScanState("failed");
    }
  }

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader
        title={<span className="inline-flex items-center gap-2">{t("alerts.title")} {unread ? <Badge tone="accent">{t("alerts.unread_badge", { n: unread })}</Badge> : null}</span>}
        description="Changes in your installed base: lifecycle status from confirmed records, spares that ran out, risk scores that crossed the alert threshold, and OEM service bulletins that match your machines."
        actions={<>
          <ButtonLink href="/alerts/health" variant="ghost">Alert health</ButtonLink>
          <Button onClick={scan} disabled={scanState === "queued" || scanState === "running"}>{t("alerts.check_now")}</Button>
          <Button variant="primary" onClick={() => read("all")} disabled={busy || !unread}>{t("alerts.mark_all_read")}</Button>
        </>}
      />

      {(scanState || scanNote) && (
        <div className="mb-4 flex flex-wrap items-center gap-3" role="status">
          {scanState && scanState !== "succeeded" && <JobProgress state={scanState} />}
          {scanNote && <p className="text-sm text-ink-muted">{scanNote}</p>}
        </div>
      )}
      {actionError != null && <ErrorNotice error={actionError} className="mb-4" />}

      <MayRead read="/lines/{line_id}/live-alerts"><LiveAlertsPanel /></MayRead>

      <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-5">
        {counts ? <>
          <Stat label="Unread" value={counts.unread} tone={counts.unread ? "accent" : undefined} hint="Only you see your read state" />
          <Stat label="Lifecycle changes" value={counts.lifecycle} tone={counts.lifecycle ? "danger" : undefined} hint="From confirmed records" />
          <Stat label="Spares at zero" value={counts.spares} tone={counts.spares ? "danger" : undefined} hint="For parts you have installed" />
          <Stat label="Risk threshold" value={counts.risk} hint="Rule verdict, weights versioned" />
          <Stat label="Service bulletins" value={counts.bulletins} hint="Open OEM bulletins on your machines" />
        </> : [0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-[86px]" />)}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <Card aria-labelledby="alert-list-title" className="min-w-0">
          <CardHeader
            title={<span id="alert-list-title">Alert list</span>}
            subtitle="Newest first. Each alert says what it is based on; open one to see the device."
          />
          <div className="border-b border-line px-4 py-2">
            <div role="tablist" aria-label={t("alerts.filter_aria")} className="-mx-1 flex gap-1 overflow-x-auto">
              {FILTERS.map((f) => (
                <button key={f.value} role="tab" type="button" aria-selected={filter === f.value}
                  onClick={() => setFilter(f.value)}
                  className={cx("h-10 shrink-0 rounded-md px-3 text-sm md:h-8",
                    filter === f.value ? "bg-accent-soft font-medium text-accent-strong" : "text-ink-muted hover:bg-surface-sunken hover:text-ink")}>
                  {t(`alerts.filter.${f.value}`)}
                </button>
              ))}
            </div>
          </div>
          <div className="px-4 py-3">
            {page.error != null ? (
              <ErrorNotice error={page.error} />
            ) : shown === null ? (
              <div className="space-y-2" aria-busy="true" aria-label="Loading alerts">
                {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}
              </div>
            ) : shown.length === 0 ? (
              items && items.length > 0 ? (
                <EmptyState title="Nothing in this view" body="No alerts match this filter. Pick All alerts to see everything."
                  action={<Button onClick={() => setFilter("all")}>Show all alerts</Button>} />
              ) : (
                <EmptyState
                  title="No alerts yet"
                  body="Alerts appear when a device's lifecycle status changes, a spare runs out, a risk score crosses the threshold, or an OEM service bulletin matches one of your machines. Add machines and a storeroom so there is something to watch."
                  action={<ButtonLink href="/plants" variant="primary">Add machines</ButtonLink>}
                />
              )
            ) : (
              <DataTable<Alert> tableId="alerts" label="Alert list" noun={{ one: "alert", many: "alerts" }} columns={columns} rows={shown}
                rowId={(a) => a.id} defaultSort={{ id: "when", dir: "desc" }} maxHeightClass="max-h-[75vh]" />
            )}
          </div>
        </Card>
        <DigestSettings />
      </div>
    </div>
  );
}

function AlertBody({ a }: { a: Alert }) {
  const { t } = useT();
  const trust = trustLabel(a);
  const from = a.kind === "lifecycle_change" ? lifecycleValue(a.old_value) : null;
  const to = a.kind === "lifecycle_change" ? lifecycleValue(a.new_value) : null;
  return (
    <div className="min-w-64">
      <p className={cx("text-sm text-ink", !a.read && "font-semibold")}>{a.title}</p>
      <p className="mt-1 text-sm text-ink-muted">{a.body}</p>
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs">
        {a.catalog_number && <PartChip catalog={a.catalog_number} />}
        {from && to && (
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <StatusPill status={from} /> <span aria-hidden className="text-ink-faint">→</span><span className="sr-only">to</span> <StatusPill status={to} />
          </span>
        )}
        {a.kind === "spare_zero" && <span className="tabular-nums text-ink-muted">{t("alerts.on_shelf")} {a.old_value} → <span className="font-medium text-danger">0</span></span>}
        {a.kind === "service_bulletin" && <span className="text-ink-muted">{t("alerts.severity")} <span className="font-medium text-ink">{a.new_value}</span></span>}
        {a.kind === "risk_threshold" && <span className="tabular-nums text-ink-muted">{t("alerts.risk")} {a.old_value} → <span className="font-medium text-ink">{a.new_value}</span></span>}
        <span className="text-ink-muted">
          <span className="font-medium text-ink">{trust.label}</span>{" · "}
          {a.source_url
            ? <a href={a.source_url} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">{trust.detail}<span className="sr-only"> (source, opens in a new tab)</span></a>
            : trust.detail}
        </span>
      </div>
    </div>
  );
}
