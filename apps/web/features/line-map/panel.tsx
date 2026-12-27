"use client";
/** Beside the picture (brief 340): Find a machine, who needs someone now, the area in view, or the chosen machine's
 *  card. Everything the picture can do is here too, for a keyboard or a screen reader. */
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { cx, Input } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { WhatIfLink } from "../line-sim/what-if-link";
import { MachineCardBody } from "../machine-card";
import type { Marks } from "../map-overlays/types";
import type { Area } from "./areas";
import { attention, groupOf, type Group } from "./focus";
import { GROUP_TEXT, minutesIn } from "./label-body";
import { MapList } from "./map-list";
import { MAP_STATES, statusOf } from "./state";
import type { LiveMachine } from "../live/types";

// Loaded when a card is first opened: the map's first load does not carry it.
const FixCard = dynamic(() => import("./fix-card").then((m) => m.FixCard), { ssr: false });

export interface LineMachine { id: string; name: string; live: LiveMachine | undefined; buffer?: string | null }

const FOUND = 8;
/** What the fix card already says about a stopped machine. */
const FIXED_ABOVE = ["what_to_do"] as const;
const BY_GROUP: Group[] = ["stopped", "waiting", "nodata", "running"];

function Row({ m, holding, nowMs, area, onIt, onSelect }: { m: LineMachine; holding: boolean; nowMs: number; area?: string; onIt?: string; onSelect: (id: string) => void }) {
  const status = statusOf(m.live);
  const s = MAP_STATES[status.state];
  const group = groupOf(status.state);
  const minutes = group === "stopped" ? minutesIn(status.since, nowMs) : null;
  return (
    <li>
      <button type="button" data-row={m.id} data-state={status.state} onClick={() => onSelect(m.id)}
        className="block min-h-11 w-full border-b border-line px-1 py-2 text-left hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-focus">
        <span className="block break-words text-sm font-semibold text-ink">{m.name}</span>
        <span className={cx("block text-sm font-semibold", GROUP_TEXT[group])}><span aria-hidden>{s.glyph} </span>{s.label}{minutes != null ? ` ${minutes} min` : ""}</span>
        {onIt && <span data-on-it className="block text-xs font-semibold text-ink">{onIt}</span>}
        <span className="block text-xs text-ink-muted">
          {[status.reason ?? m.live?.reason_text, holding ? "Holding the line back" : null, area].filter(Boolean).join(". ")}
        </span>
      </button>
    </li>
  );
}

function MachinePanel({ m, holding, area, nowMs }: { m: LineMachine; holding: boolean; area?: string; nowMs: number }) {
  const status = statusOf(m.live);
  const group = groupOf(status.state);
  const minutes = minutesIn(status.since, nowMs);
  const sample = !API_CONFIGURED && m.id.startsWith("sample-");
  const lineId = useParams<{ id: string }>().id;
  const [fixing, setFixing] = useState(false);
  const box = useRef<HTMLElement>(null);
  // The card is what was asked for: a screen reader starts there, and a phone scrolls to it.
  useEffect(() => { box.current?.focus({ preventScroll: true }); box.current?.scrollIntoView({ block: "nearest" }); }, [m.id]);
  return (
    <section ref={box} tabIndex={-1} data-machine-card={m.id} aria-label={`${m.name}: machine card`}
      className="rounded-lg border border-line bg-surface p-3 shadow-card focus-visible:outline-2 focus-visible:outline-focus">
      <h2 className="break-words text-lg font-semibold text-ink">{m.name}</h2>
      <p className={cx("text-sm font-semibold", GROUP_TEXT[group])}>
        {MAP_STATES[status.state].label}{group === "stopped" && minutes != null ? ` for ${minutes} min` : ""}
      </p>
      <p className="text-sm text-ink">
        {status.reason ?? m.live?.reason_text ?? (group === "nodata" ? "No data from this machine, so nothing is shown as running." : null)}
        {holding && " Holding the line back."}
      </p>
      {area && <p className="text-xs text-ink-muted">{area}</p>}
      {m.buffer && <p className="text-xs text-ink-muted">After it: {m.buffer}</p>}
      <div className="mt-2">
        <FixCard key={m.id} machineId={m.id} lineId={lineId} onStopped={setFixing}
          hint={{ name: m.name, stopped: group === "stopped", reason: status.reason, since: status.since }} />
      </div>
      {!sample && <div className="mt-2"><MachineCardBody key={m.id} machineId={m.id} name={m.name} omit={fixing ? FIXED_ABOVE : undefined} /></div>}
      <Link href={`/machines/${encodeURIComponent(m.id)}`} className="mt-2 inline-flex min-h-11 items-center text-sm font-semibold text-ink underline underline-offset-2">
        Open the machine page
      </Link>
      {!sample && <div><WhatIfLink lineId={lineId} machineId={m.id} /></div>}
    </section>
  );
}

export function Panel({ machines, areas, area, selected, constraintId, marks, nowMs, onSelect, phone }: {
  /** In flow order. */
  machines: ReadonlyArray<LineMachine>; areas: ReadonlyArray<Area>; area: Area | null; selected: string | null;
  constraintId: string | null; marks?: Marks; nowMs: number; onSelect: (machineId: string) => void; phone: boolean;
}) {
  const [find, setFind] = useState("");
  const q = find.trim().toLowerCase();
  const byId = new Map(machines.map((m) => [m.id, m]));
  const areaName = new Map(areas.flatMap((a) => a.machine_ids.map((id) => [id, a.name] as const)));
  const states = new Map(machines.map((m) => [m.id, statusOf(m.live).state]));
  const rows = (label: string, list: ReadonlyArray<LineMachine>, withArea = true) => (
    <ul aria-label={label}>
      {list.map((m) => (
        <Row key={m.id} m={m} onIt={marks?.get(m.id)?.find((k) => k.overlay === "onit")?.text} holding={m.id === constraintId} nowMs={nowMs} area={withArea ? areaName.get(m.id) : undefined}
          onSelect={(id) => { setFind(""); onSelect(id); }} />
      ))}
    </ul>
  );
  const heading = "mb-1 text-sm font-semibold text-ink";
  const chosen = selected ? byId.get(selected) : undefined;

  let body;
  if (q) {
    const found = machines.filter((m) => m.name.toLowerCase().includes(q));
    body = (
      <>
        <h2 className={heading} role="status">{found.length} found</h2>
        {rows("Machines found", found.slice(0, FOUND))}
        {found.length > FOUND && <p className="mt-1 text-xs text-ink-muted">Type more of the name to see the rest.</p>}
      </>
    );
  } else if (chosen) {
    body = <MachinePanel m={chosen} holding={chosen.id === constraintId} area={areaName.get(chosen.id)} nowMs={nowMs} />;
  } else if (area) {
    const inArea = area.machine_ids.map((id) => byId.get(id)!).filter(Boolean);
    body = (
      <>
        <h2 className={heading}>{area.name}</h2>
        {rows(`Machines in ${area.name}`, [...inArea].sort((a, b) => BY_GROUP.indexOf(groupOf(states.get(a.id))) - BY_GROUP.indexOf(groupOf(states.get(b.id)))), false)}
      </>
    );
  } else {
    const stopped = attention(machines.map((m) => m.id), states, new Map(machines.map((m) => [m.id, statusOf(m.live).since])));
    const holding = constraintId && !stopped.includes(constraintId) ? byId.get(constraintId) : undefined;
    body = (
      <>
        <h2 className={heading}>Needs someone now</h2>
        {stopped.length ? rows("Needs someone now", stopped.map((id) => byId.get(id)!)) : <p className="text-sm text-ink-muted">Nothing is stopped.</p>}
        {holding && <div className="mt-4"><h2 className={heading}>Setting the pace</h2>{rows("Setting the pace", [holding])}</div>}
        {!areas.length && (
          <div className="mt-4">
            <h2 className={heading}>All machines</h2>
            {/* A phone has no 2D picture, so it gets the whole cards; beside a picture, plain rows. */}
            {phone
              ? <MapList label="Machines in flow order" machines={machines} constraintId={constraintId} marks={marks} onSelect={onSelect} />
              : rows("All machines", machines)}
          </div>
        )}
      </>
    );
  }
  return (
    <aside aria-label="Machines" className="flex min-w-0 flex-col gap-3">
      <Input type="search" aria-label="Find a machine" placeholder="Find a machine" autoComplete="off" value={find}
        onChange={(e) => setFind(e.target.value)} className="min-h-11 w-full" />
      <div>{body}</div>
    </aside>
  );
}
