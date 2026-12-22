"use client";
/**
 * My work (brief 104): the maintenance technician's home. Today on my lines: open incidents (assigned to me first),
 * PMs due today or overdue on my machines, open work orders, then quick tools: fault code, scan a machine, find a
 * part with stock, voice. Big targets, no KPI charts, no roadmap, no PLC diffs (all still one tap away on a machine).
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Input, PageHeader, Select } from "@/components/ui/primitives";
import { useShell } from "@/components/shell/shell-state";
import { listIncidents } from "@/features/incidents/api";
import { isDueNow, pmDue } from "@/features/machines/pm-due";
import { getLine, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listTasks } from "@/features/pm/api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import { API_CONFIGURED } from "@/lib/api";
import { myLineIds } from "./logic";
import { faultCodeHref, machineFromScan, onMyLines, partLookupHref, sortIncidents } from "./my-work";
import { usePersona } from "./persona-provider";
import { formatDate } from "@/lib/i18n";
import { useT } from "@/lib/i18n/use-locale";

const enc = encodeURIComponent;
const BIG = "h-12 text-base";
const MAX_MACHINES = 20;

function Section({ title, count, children, action }: { title: string; count?: number | null; children: ReactNode; action?: ReactNode }) {
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2">{title}{count != null && <Badge tone={count ? "accent" : "neutral"}>{count}</Badge>}</span>} actions={action} />
      <div className="px-4 py-3">{children}</div>
    </Card>
  );
}

export function MyWorkView() {
  const { t: tr, locale } = useT();
  const { profile, homeLineId } = usePersona();
  const { lastLine } = useShell();
  const router = useRouter();
  const ids = profile ? myLineIds(profile.lines) : [];
  const lineIds = ids.length ? ids : [homeLineId ?? lastLine].filter((x): x is string => !!x);
  const key = lineIds.join(",");
  const me = profile?.user_id ?? null;

  const work = useLoad(async () => {
    if (!lineIds.length) return null;
    const lines = (await Promise.all(lineIds.map((id) => getLine(id).catch(() => null)))).filter((l) => l != null);
    const machines = (await Promise.all(lines.map((l) => listMachines(l.id).catch(() => [])))).flat();
    const [incidents, tasks, orders] = await Promise.all([
      listIncidents({ status: ["open", "monitoring"] }).catch(() => null),
      Promise.all(lines.map((l) => listTasks(l.id).catch(() => []))),
      Promise.all(machines.slice(0, MAX_MACHINES).map((m) => listMachineWorkOrders(m.id).catch(() => []))),
    ]);
    const today = new Date();
    const names = Object.fromEntries(machines.map((m) => [m.id, m.name]));
    return {
      lines, machines,
      incidents: incidents ? sortIncidents(onMyLines(incidents.items, new Set(lines.map((l) => l.id)), new Set(machines.map((m) => m.id))), me) : null,
      pms: tasks.flat().filter((t) => t.status === "active").map((t) => ({ t, due: pmDue(t, today) }))
        .filter((x) => isDueNow(x.due.state)).sort((a, b) => (b.due.daysLate ?? 0) - (a.due.daysLate ?? 0))
        .map((x) => ({ ...x, machine: names[x.t.machine_id] ?? x.t.machine_name ?? "" })),
      orders: orders.flat().filter((o) => !o.closed_at).sort((a, b) => b.opened_at.localeCompare(a.opened_at)).slice(0, 10)
        .map((o) => ({ o, machine: o.machine_id ? names[o.machine_id] ?? "" : "" })),
    };
  }, [key, me]);

  const [code, setCode] = useState("");
  const [codeMachine, setCodeMachine] = useState("");
  const [scan, setScan] = useState("");
  const [scanMiss, setScanMiss] = useState(false);
  const [part, setPart] = useState("");
  const machines = work.data?.machines ?? [];

  const openScan = (text: string) => {
    const id = machineFromScan(text, machines);
    setScanMiss(!id);
    if (id) router.push(`/machines/${enc(id)}`);
  };
  const scanImage = async (file: File | undefined) => {
    if (!file) return;
    const Detector = (globalThis as { BarcodeDetector?: new (o: { formats: string[] }) => { detect: (b: ImageBitmap) => Promise<{ rawValue: string }[]> } }).BarcodeDetector;
    if (!Detector) { setScanMiss(true); return; }
    try {
      const found = await new Detector({ formats: ["qr_code"] }).detect(await createImageBitmap(file));
      openScan(found[0]?.rawValue ?? "");
    } catch { setScanMiss(true); }
  };
  const submit = (fn: () => void) => (e: FormEvent) => { e.preventDefault(); fn(); };

  return (
    <div className="mx-auto max-w-[1100px] space-y-5">
      <PageHeader title={tr("work.title")} description={work.data?.lines.length ? tr("work.today_on", { lines: work.data.lines.map((l) => l.name).join(", ") }) : tr("work.today_yours")}
        actions={!API_CONFIGURED ? <Badge tone="info">{tr("work.sample")}</Badge> : undefined} />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <form onSubmit={submit(() => codeMachine && code.trim() && router.push(faultCodeHref(codeMachine, code)))} className="rounded-lg border border-line bg-surface p-3 shadow-card" aria-label={tr("work.fault_code")}>
          <label className="block text-sm font-semibold text-ink" htmlFor="mw-code">{tr("work.fault_code")}</label>
          <Select aria-label={tr("work.machine_for_code")} className={`${BIG} mt-2 w-full`} value={codeMachine} onChange={(e) => setCodeMachine(e.target.value)}>
            <option value="">{tr("work.machine_opt")}</option>
            {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </Select>
          <div className="mt-2 flex gap-2">
            <Input id="mw-code" className={BIG} placeholder="E-415" value={code} onChange={(e) => setCode(e.target.value)} />
            <Button type="submit" variant="primary" className={BIG} disabled={!codeMachine || !code.trim()}>{tr("work.go")}</Button>
          </div>
        </form>
        <form onSubmit={submit(() => openScan(scan))} className="rounded-lg border border-line bg-surface p-3 shadow-card" aria-label={tr("work.open_machine")}>
          <label className="block text-sm font-semibold text-ink" htmlFor="mw-scan">{tr("work.scan_type")}</label>
          <div className="mt-2 flex gap-2">
            <Input id="mw-scan" className={BIG} placeholder={tr("work.tag_ph")} value={scan} onChange={(e) => { setScan(e.target.value); setScanMiss(false); }} />
            <Button type="submit" className={BIG}>{tr("work.open")}</Button>
          </div>
          <label className="mt-2 flex h-12 cursor-pointer items-center justify-center rounded-md border border-dashed border-line-strong text-sm text-ink-muted hover:bg-surface-sunken">
            {tr("work.scan_camera")}
            <input type="file" accept="image/*" capture="environment" className="sr-only" onChange={(e) => void scanImage(e.target.files?.[0])} />
          </label>
          {scanMiss && <p className="mt-1 text-xs text-danger" role="status">{tr("work.no_match")}</p>}
        </form>
        <form onSubmit={submit(() => part.trim() && router.push(partLookupHref(part)))} className="rounded-lg border border-line bg-surface p-3 shadow-card" aria-label={tr("work.find_part_form")}>
          <label className="block text-sm font-semibold text-ink" htmlFor="mw-part">{tr("work.find_part")}</label>
          <div className="mt-2 flex gap-2">
            <Input id="mw-part" className={BIG} placeholder={tr("work.part_ph")} value={part} onChange={(e) => setPart(e.target.value)} />
            <Button type="submit" className={BIG} disabled={!part.trim()}>{tr("work.find")}</Button>
          </div>
          <p className="mt-2 text-xs text-ink-muted">{tr("work.part_note")}</p>
        </form>
        <div className="flex flex-col gap-2 rounded-lg border border-line bg-surface p-3 shadow-card">
          <span className="text-sm font-semibold text-ink">{tr("work.hands_busy")}</span>
          <Link href={lineIds[0] ? `/voice/${enc(lineIds[0])}` : "/voice"} className="flex h-12 items-center justify-center rounded-md bg-accent text-base font-medium text-accent-ink hover:opacity-90">{tr("work.voice")}</Link>
          <Link href="/incidents/new" className="flex h-12 items-center justify-center rounded-md border border-line text-base text-ink hover:bg-surface-sunken">{tr("work.incident")}</Link>
        </div>
      </div>

      {!lineIds.length ? (
        <EmptyState title={tr("work.no_line")} body={tr("work.no_line_body")} />
      ) : work.error != null ? <ErrorNotice error={work.error} />
        : !work.data ? <SkeletonRows rows={6} label={tr("work.loading")} /> : (
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title={tr("work.incidents")} count={work.data.incidents?.length ?? null} action={<Link className="text-sm text-accent-strong hover:underline" href="/incidents">{tr("work.all")}</Link>}>
              {!work.data.incidents ? <p className="text-sm text-ink-muted">{tr("work.unavailable")}</p> : work.data.incidents.length === 0 ? <p className="text-sm text-ink-muted">{tr("work.no_incidents")}</p> : (
                <ul className="divide-y divide-line">
                  {work.data.incidents.slice(0, 12).map((i) => (
                    <li key={i.id}>
                      <Link href={`/incidents/${enc(i.id)}`} className="flex min-h-12 flex-wrap items-center gap-2 py-2 hover:bg-surface-sunken">
                        <span className="min-w-0 flex-1 font-medium text-ink">{i.title}</span>
                        {i.owner_id && i.owner_id === me && <Badge tone="accent">{tr("work.mine_tag")}</Badge>}
                        <Badge tone={i.status === "open" ? "danger" : "info"}>{tr(`work.inc_${i.status}`)}</Badge>
                        <span className="w-full text-xs text-ink-muted">{i.machine_name ?? i.line_name ?? ""}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
            <Section title={tr("work.pms")} count={work.data.pms.length}>
              {work.data.pms.length === 0 ? <p className="text-sm text-ink-muted">{tr("work.no_pms")}</p> : (
                <ul className="divide-y divide-line">
                  {work.data.pms.slice(0, 15).map(({ t, due, machine }) => (
                    <li key={t.id}>
                      <Link href={`/machines/${enc(t.machine_id)}/pm?view=tasks`} className="flex min-h-12 flex-wrap items-center gap-2 py-2 hover:bg-surface-sunken">
                        <span className="min-w-0 flex-1 text-ink"><span className="font-medium">{t.title}</span><span className="block text-xs text-ink-muted">{machine || tr("work.machine")}</span></span>
                        <Badge tone={due.state === "overdue" ? "danger" : "accent"}>
                          {due.state === "overdue" ? tr("work.days_overdue", { n: due.daysLate ?? 0 }) : due.state === "today" ? tr("work.today") : tr("work.never")}
                        </Badge>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
            <Section title={tr("work.orders")} count={work.data.orders.length}>
              {work.data.orders.length === 0 ? <p className="text-sm text-ink-muted">{tr("work.no_orders")}</p> : (
                <ul className="divide-y divide-line">
                  {work.data.orders.map(({ o, machine }) => (
                    <li key={o.id}>
                      <Link href={o.machine_id ? `/machines/${enc(o.machine_id)}/work-orders` : "/work-orders"} className="flex min-h-12 flex-wrap items-center gap-2 py-2 hover:bg-surface-sunken">
                        <span className="min-w-0 flex-1 text-ink"><span className="font-medium">{o.description ?? o.external_id}</span><span className="block text-xs text-ink-muted">{tr("work.opened", { machine: machine || tr("work.machine"), date: formatDate(locale, o.opened_at, { month: "short", day: "numeric" }) })}</span></span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
            <Section title={tr("work.machines")} count={machines.length}>
              <ul className="grid gap-2 sm:grid-cols-2">
                {machines.map((m) => (
                  <li key={m.id}><Link href={`/machines/${enc(m.id)}`} className="flex h-12 items-center rounded-md border border-line px-3 text-ink hover:bg-surface-sunken">{m.name}</Link></li>
                ))}
              </ul>
            </Section>
          </div>
        )}
    </div>
  );
}
