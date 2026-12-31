"use client";
/** Everything about one machine (brief 309): the sections the server sent for this role, each with where it came from
 *  and how old it is. Also usable on its own, without the popover. */
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Skeleton } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { ClockNote } from "../source-clock/lazy";
import { getSummary } from "./api";
import { ageLabel, merge, pct, SECTION_TITLES, shown } from "./logic";
import type { MachineSummary, SectionKey, Sections } from "./types";
import { withNotRead } from "@/features/parts-read/logic";
import { PartsNotReadNote } from "@/features/parts-read/note";

const TemporaryRepairs = dynamic(() => import("../carry/temporary-list").then((m) => m.TemporaryRepairs));

const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "no date");

function Rows({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-2 gap-x-3 gap-y-1">
      {items.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-ink-muted">{label}</dt>
          <dd className="break-words font-medium tabular-nums">{value ?? "not recorded"}</dd>
        </div>
      ))}
    </dl>
  );
}

function List({ empty, children }: { empty: string; children: ReactNode[] }) {
  return children.length ? <ul className="space-y-1">{children}</ul> : <p className="text-ink-muted">{empty}</p>;
}

const BODY: { [K in SectionKey]: (s: NonNullable<Sections[K]>) => ReactNode } = {
  identity: (s) => <Rows items={[["Make", s.make], ["Model", s.model], ["Serial", s.serial_number], ["Asset number", s.asset_number]]} />,
  live: (s) => (
    <>
      <p className="font-semibold">{s.state_label}{s.stale && <span className="ml-2 text-danger">Data is stale</span>}</p>
      <Rows items={[
        ["Speed", s.speed == null ? null : `${s.speed} ${s.speed_unit ?? ""}`], ["OEE today", pct(s.oee_today)],
        ["Good today", s.good_today == null && !s.parts_not_read ? undefined : withNotRead(s.good_today ?? 0, s.parts_not_read).toLocaleString("en-US")],
        ["Scrap today", s.scrap_today == null ? undefined : (s.scrap_today + (s.parts_not_read?.reject ?? 0)).toLocaleString("en-US")],
      ]} />
      <PartsNotReadNote value={s.parts_not_read} counted={s.good_today ?? 0} rejects={s.scrap_today ?? 0} className="mt-2" />
    </>
  ),
  stop: (s) => (
    <p className="font-semibold text-danger">
      {s.reason_text ?? s.reason_code ?? "Stopped, no reason given"}
      {s.fault_code && s.reason_text ? ` (${s.fault_code})` : ""}{s.minutes != null ? `, ${s.minutes} min` : ""}
    </p>
  ),
  what_to_do: (s) => (s.fix ? <p className="font-medium">{s.fix}</p> : <p className="text-ink-muted">{s.note}</p>),
  data_points: (s) => (
    <List empty="No tags are mapped to this machine.">
      {s.points.map((p) => (
        <li key={`${p.role}-${p.name}`} className="flex justify-between gap-2">
          <span className="min-w-0 break-all">{p.name}</span>
          <span className="shrink-0 tabular-nums">{p.value ?? "no value"} {p.unit} · {when(p.at)}</span>
        </li>
      ))}
    </List>
  ),
  alarms: (s) => (
    <>
      <p className="font-medium">{s.active.length} active</p>
      <List empty="No alarms recorded.">
        {s.recent.map((a, i) => (
          <li key={`${a.code}-${i}`}>
            <span className="font-medium">{a.code}</span> {a.text}
            <span className="text-ink-muted"> · {a.origin === "robot" ? "robot" : "HMI"} · {a.origin === "robot" ? when(a.raised_at) : a.cleared_at ? "cleared" : "active"}</span>
          </li>
        ))}
      </List>
    </>
  ),
  controls: (s) => (
    <List empty="No PLC or I/O modules on file.">
      {s.modules.map((m, i) => (
        <li key={`${m.catalog_number}-${i}`} className="flex flex-wrap justify-between gap-2">
          <span><span className="font-medium">{m.catalog_number}</span>{m.firmware ? ` · firmware ${m.firmware}` : ""}</span>
          <span className="text-ink-muted">lifecycle: {m.lifecycle.replaceAll("_", " ")}
            {m.lifecycle_source?.startsWith("http") && <> · <a className="underline" href={m.lifecycle_source} target="_blank" rel="noreferrer">source</a></>}
          </span>
        </li>
      ))}
    </List>
  ),
  maintenance: (s) => (
    <>
      <p className="font-medium">{s.open_count} open work {s.open_count === 1 ? "order" : "orders"}</p>
      <ul>{s.open.map((o) => <li key={o.id}>{o.number ? `${o.number}: ` : ""}{o.description ?? o.type}</li>)}</ul>
      <Rows items={[
        ["Next PM", s.next_pm ? `${s.next_pm.title}, ${s.next_pm.due_at ? `due ${when(s.next_pm.due_at)}` : "never done"}` : "none planned"],
        ["Last fix", s.last_fix ? `${s.last_fix.text} (${when(s.last_fix.at)})` : "none recorded"],
      ]} />
    </>
  ),
  spares: (s) => (
    <List empty="No critical spares listed for this machine.">
      {s.items.map((i) => (
        <li key={i.catalog_number} className="flex flex-wrap justify-between gap-2">
          <span><span className="font-medium">{i.catalog_number}</span> {i.description}</span>
          <span className={i.below_min ? "font-semibold text-danger" : "text-ink-muted"}>
            {i.on_hand == null ? "no storeroom count" : `${i.on_hand} on hand, min ${i.min_qty}`}{i.below_min && i.on_hand != null ? " (below min)" : ""}
          </span>
        </li>
      ))}
    </List>
  ),
  documents: (s) => (
    <>
      <List empty="No documents on the machine record.">
        {s.documents.map((d, i) => (
          <li key={`${d.title}-${i}`}>
            {d.link ? <a className="underline" href={d.link} target="_blank" rel="noreferrer">{d.title}</a> : d.title}
            <span className="text-ink-muted"> · {d.kind.replaceAll("_", " ")}{d.reference ? ` · ${d.reference}` : ""}</span>
          </li>
        ))}
      </List>
      {s.fault_code_count > 0 && (
        <>
          <p className="mt-1 font-medium">Fault codes ({s.fault_code_count})</p>
          <ul>{s.fault_codes.map((c) => <li key={c.code}><span className="font-medium">{c.code}</span> {c.meaning}</li>)}</ul>
        </>
      )}
    </>
  ),
  process: (s) => (
    <List empty="No process parameters are watched.">
      {s.parameters.map((p) => (
        <li key={p.name} className="flex justify-between gap-2">
          <span>{p.name}: <span className="tabular-nums">{p.value ?? "no value"} {p.unit}</span></span>
          <span className={p.in_spec === false ? "font-semibold text-danger" : "text-ink-muted"}>
            {p.in_spec == null ? "no spec" : p.in_spec ? "in spec" : "out of spec"}
          </span>
        </li>
      ))}
    </List>
  ),
  oee_trend: (s) => (
    <List empty="No production counts in the last 7 days.">
      {s.days.map((d) => (
        <li key={d.day} className="flex justify-between"><span>{when(`${d.day}T12:00:00`)}</span><span className="tabular-nums">{pct(d.oee)}</span></li>
      ))}
    </List>
  ),
  losses: (s) => (
    <List empty="No unplanned stops in the last 7 days.">
      {s.items.map((l) => (
        <li key={l.reason} className="flex justify-between gap-2"><span>{l.reason}</span><span className="shrink-0 tabular-nums">{Math.round(l.minutes)} min · {l.stops} stops</span></li>
      ))}
    </List>
  ),
};

function Block<K extends SectionKey>({ name, sections }: { name: K; sections: Sections }) {
  const s = sections[name] as NonNullable<Sections[K]>;
  return (
    <section aria-label={SECTION_TITLES[name]} className="border-t border-line py-2">
      <h3 className="font-semibold text-ink">{SECTION_TITLES[name]}</h3>
      <div className="mt-1">{BODY[name](s)}</div>
      <p className="mt-1 text-ink-faint">{s.source} · {ageLabel(s.age_seconds)}</p>
    </section>
  );
}

export function MachineCardBody({ machineId, name, omit }: {
  machineId: string; name: string;
  /** Sections the page around this card already shows (brief 344). */
  omit?: ReadonlyArray<SectionKey>;
}) {
  const [summary, setSummary] = useState<MachineSummary | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const first = await getSummary(machineId, "first");
        if (!alive) return;
        setSummary(first);
        if (first.later.length) {
          const later = await getSummary(machineId, "later");
          if (alive) setSummary(merge(first, later));
        }
      } catch (e) {
        if (alive) setError(e);
      }
    })();
    return () => { alive = false; };
  }, [machineId]);

  return (
    <div className="text-xs text-ink">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <Link href={`/machines/${encodeURIComponent(machineId)}`} className="text-sm font-semibold underline underline-offset-2">{name}</Link>
        {!API_CONFIGURED && <Badge>Sample data</Badge>}
      </div>
      {error != null && <ErrorNotice error={error} />}
      <ClockNote machineId={machineId} compact />
      <TemporaryRepairs machineId={machineId} compact />
      {!summary && error == null && <div aria-label="Loading machine card" className="space-y-2"><Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-full" /></div>}
      {summary && shown(summary).filter((key) => !omit?.includes(key)).map((key) => <Block key={key} name={key} sections={summary.sections} />)}
      {summary && summary.later.length > 0 && error == null && <p className="border-t border-line py-2 text-ink-muted" role="status">Loading OEE trend and losses…</p>}
    </div>
  );
}
