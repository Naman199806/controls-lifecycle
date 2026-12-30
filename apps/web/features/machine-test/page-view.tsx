"use client";
/** Test on one machine (brief 374): start it, tap what you see, read and print the result. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { getConnection, getMap } from "@/features/connections/api";
import { SaidFields, sourceName } from "@/features/connections/source-identity";
import { listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { useIdentityT } from "@/lib/i18n/identity";
import { useMachineTestT } from "@/lib/i18n/machinetest";
import { getRun, listRuns, type Report } from "./api";
import { when } from "./logic";
import { Phone } from "./phone";
import { Result } from "./result";
import { StartForm } from "./start";

const REFRESH_MS = 15_000;

export function MachineTestPage({ connectionId }: { connectionId: string }) {
  const { t, locale } = useMachineTestT();
  const { t: who } = useIdentityT();
  const [report, setReport] = useState<Report | null>(null);
  const [fresh, setFresh] = useState(false);
  const ctx = useLoad(async () => {
    const connection = await getConnection(connectionId);
    const [machines, map, runs] = await Promise.all([listMachines(connection.line_id), getMap(connectionId), listRuns(connectionId)]);
    const mapped = new Set(map.filter((m) => m.role === "run_state").map((m) => m.machine_id));
    return { connection, machines: machines.filter((m) => !API_CONFIGURED || mapped.has(m.id)), latest: runs[0] ? await getRun(runs[0].id) : null };
  }, [connectionId]);
  const shown = fresh ? null : (report ?? ctx.data?.latest ?? null);
  const id = shown?.run.running ? shown.run.id : null;

  useEffect(() => {
    if (!id) return;
    // a failed refresh keeps what is shown; the next one tries again
    const timer = window.setInterval(() => { getRun(id).then(setReport, () => {}); }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [id]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label={t("machinetest.loading")} />;
  const { connection, machines } = ctx.data;
  const back = `/settings/integrations/connections?id=${encodeURIComponent(connectionId)}`;
  const name = sourceName(shown?.identity);
  const show = (r: Report) => { setReport(r); setFresh(false); };
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div>
        <p className="text-sm text-ink-muted print:hidden"><Link className="inline-flex min-h-10 items-center text-accent-strong hover:underline" href={back}>{t("machinetest.back")}</Link></p>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold text-ink">{t("machinetest.title")}</h2>
          {!API_CONFIGURED && <Badge tone="info">{t("machinetest.sample")}</Badge>}
        </div>
        <p className="text-sm text-ink-muted">{t("machinetest.intro")}</p>
        <p className="mt-1 text-sm font-medium text-ink">{t("machinetest.read_only")}</p>
      </div>
      {shown && (
        <Card className="space-y-1 p-4">
          {/* a source that names itself is shown by that name, not by our guess */}
          {shown.run.source !== "simulator" && name ? <Badge tone="info">{who("identity.says", { name })}</Badge>
            : <Badge tone={shown.run.source === "real" ? "info" : "accent"}>{t(`machinetest.source_${shown.run.source}`)}</Badge>}
          {shown.simulator && <Badge tone="accent">{who("identity.simulator", { name: shown.simulator.name })}</Badge>}
          <p className="text-sm text-ink">{t("machinetest.who", { machine: shown.run.machine_name ?? "-", person: shown.run.person_name,
            start: when(shown.run.started_at, locale), end: when(shown.run.stopped_at ?? shown.run.ends_at, locale) })}</p>
          <p className="text-sm text-ink-muted">{t("machinetest.connection", { name: `${shown.endpoint_label}${shown.line_name ? ` · ${shown.line_name}` : ""}` })}</p>
          {shown.identity && name ? (
            <div className="space-y-1 pt-1">
              <p className="text-xs text-ink-muted">{who("identity.claim")}</p>
              <SaidFields said={shown.identity} />
            </div>
          ) : <p className="text-xs text-ink-faint">{t("machinetest.source_note")}</p>}
          {shown.kept_at && <p className="text-xs text-ink-faint">{t("machinetest.kept", { date: when(shown.kept_at, locale) })}</p>}
        </Card>
      )}
      {!shown ? (
        connection.last_seen ? <StartForm connectionId={connectionId} machines={machines} onStarted={show} />
          : <p className="text-sm text-ink-muted">{t("machinetest.no_values")}</p>
      ) : (
        <>
          {shown.run.running && <div className="print:hidden"><Phone report={shown} onChange={show} /></div>}
          {shown.lines.length > 0 && <Result report={shown} />}
          <div className="flex flex-wrap gap-2 print:hidden">
            <Button className="h-12" onClick={() => window.print()}>{t("machinetest.print")}</Button>
            {!shown.run.running && <Button className="h-12" onClick={() => { setReport(null); setFresh(true); }}>{t("machinetest.again")}</Button>}
          </div>
        </>
      )}
    </div>
  );
}
