"use client";
/** The result, made to be printed and sent: what they saw beside what we measured, line by line. */
import { Badge, Card } from "@/components/ui/primitives";
import { useMachineTestT } from "@/lib/i18n/machinetest";
import type { Line, Report, Stop } from "./api";
import { WrittenLimits } from "./limits";
import { TONE, clockTime, figure } from "./logic";

export function Result({ report }: { report: Report }) {
  const { t } = useMachineTestT();
  return (
    <div className="space-y-4">
      <Card aria-label={t(report.run.running ? "machinetest.so_far" : "machinetest.result")} className="p-4">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-base font-semibold text-ink">{t(report.run.running ? "machinetest.so_far" : "machinetest.result")}</h3>
          <Badge tone={TONE[report.overall]}>{t(`machinetest.overall_${report.overall}`)}</Badge>
        </div>
        <ul className="mt-3 divide-y divide-line">
          {report.lines.map((x) => <Question key={x.key} line={x} />)}
        </ul>
        {report.clock_corrected && <p className="mt-2 text-xs text-ink-muted">{t("machinetest.corrected")}</p>}
      </Card>
      <Card aria-label={t("machinetest.stops")} className="p-4">
        <h3 className="text-sm font-semibold text-ink">{t("machinetest.stops")}</h3>
        {report.stops.length === 0 ? <p className="mt-1 text-sm text-ink-muted">{t("machinetest.stops_none")}</p> : (
          <ul className="mt-2 space-y-2">{report.stops.map((s, i) => <StopRow key={i} stop={s} />)}</ul>
        )}
        <p className="mt-2 text-xs text-ink-muted">{t("machinetest.taps_apart")}</p>
      </Card>
      <Card className="p-4"><WrittenLimits limits={report.run.limits} /></Card>
    </div>
  );
}

function Question({ line }: { line: Line }) {
  const { t, locale } = useMachineTestT();
  const side = (who: "theirs" | "ours", value: number | null) => (
    <div className="min-w-0">
      <dt className="text-xs text-ink-muted">{t(`machinetest.${who}_${line.key}`)}</dt>
      <dd className="text-base font-semibold tabular-nums text-ink">{figure(value, locale)}</dd>
    </div>
  );
  return (
    <li className="break-inside-avoid py-3" data-line={line.key}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-medium text-ink">{t(`machinetest.q_${line.key}`)}</h4>
        <Badge tone={TONE[line.verdict]}>{t(`machinetest.overall_${line.verdict}`)}</Badge>
      </div>
      {line.verdict !== "not_tried" && <dl className="mt-1 grid grid-cols-2 gap-3">{side("theirs", line.theirs)}{side("ours", line.ours)}</dl>}
      {line.reason && <p className="mt-1 text-sm text-ink-muted">{t(`machinetest.why_${line.reason}`)}</p>}
      {line.cause && <p className="mt-1 text-sm text-ink">{t(`machinetest.cause_${line.cause}`)}</p>}
    </li>
  );
}

function StopRow({ stop }: { stop: Stop }) {
  const { t, locale } = useMachineTestT();
  const side = (label: string, a: string | null, b: string | null) => (
    <div className="min-w-0 rounded-md border border-line px-3 py-2">
      <div className="text-xs font-medium text-ink-muted">{label}</div>
      <div className="text-sm tabular-nums text-ink">
        {a ? `${clockTime(a, locale)} – ${b ? clockTime(b, locale) : t("machinetest.ongoing")}` : t("machinetest.none")}
      </div>
    </div>
  );
  return (
    <li className="break-inside-avoid">
      <div className="grid grid-cols-2 gap-2">{side(t("machinetest.stop_theirs"), stop.theirs_start, stop.theirs_end)}{side(t("machinetest.stop_ours"), stop.ours_start, stop.ours_end)}</div>
      <div className="mt-1"><Badge tone={stop.ok ? "success" : "danger"}>{t(stop.ok ? "machinetest.agrees" : "machinetest.differs")}</Badge></div>
    </li>
  );
}
