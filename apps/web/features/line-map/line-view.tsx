"use client";
/** "See the problem first" (brief 340), shared by the 2D and 3D maps: the picture with only the labels that matter, the
 *  strip of every machine by area, Go to the problem, and the panel with the list, Find a machine and the card. */
import { useEffect, useState, type ReactNode } from "react";
import { Button, cx } from "@/components/ui/primitives";
import { Needs } from "@/features/write-access/needs";
import type { Marks } from "../map-overlays/types";
import { flowOrder, type Area } from "./areas";
import { AreasEditor } from "./areas-editor";
import { attention, labelled, nextProblem, summarise, type Summary } from "./focus";
import { minutesIn } from "./label-body";
import { Panel, type LineMachine } from "./panel";
import { statusOf } from "./state";
import { Strip } from "./strip";
import type { Layout } from "./types";
import { useAreas } from "./use-areas";
import { usePhone } from "./use-phone";
import { usePlace } from "./use-place";

/** What a picture of the line (2D or 3D) is told to show. */
export interface PictureProps {
  /** Machines that get a label, with its priority. */
  labels: ReadonlyMap<string, number>;
  /** Area names, shown on the whole line only. */
  areaLabels: ReadonlyArray<{ id: string; name: string; machineIds: string[]; summary: Summary }>;
  /** The machines to fly to: the chosen one, or the area's; null for the whole line. */
  focus: ReadonlyArray<string> | null;
  selected: string | null;
  minutes: ReadonlyMap<string, number | null>;
  onSelect: (machineId: string) => void;
  onArea: (areaId: string) => void;
}

/** The minute, for "stopped N min"; it moves on by itself, or is the replay's moment. */
function useNow(at?: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 10_000);
    return () => clearInterval(t);
  }, []);
  return at ?? now;
}

export function LineView({ lineId, layout, machines, constraintId, kiosk, picture, marks, at }: {
  lineId: string; layout: Layout | null; machines: ReadonlyArray<LineMachine>; constraintId: string | null; kiosk: boolean;
  /** Absent where there is no picture: a line with no drawing, and the 2D map on a phone. */
  picture?: (props: PictureProps) => ReactNode;
  marks?: Marks;
  /** A replay's moment: a stop is as old as it was then. Absent for live. */
  at?: number;
}) {
  const phone = usePhone() && !kiosk;
  const now = useNow(at);
  const { place, go } = usePlace();
  const [editing, setEditing] = useState(false);

  // Flow order by the drawing; machines not on it come after.
  const drawn = layout ? flowOrder(layout) : [];
  const byId = new Map(machines.map((m) => [m.id, m]));
  const order = [...drawn.filter((id) => byId.has(id)), ...machines.map((m) => m.id).filter((id) => !drawn.includes(id))];
  const ordered = order.map((id) => byId.get(id)!);
  const states = new Map(ordered.map((m) => [m.id, statusOf(m.live).state]));
  const since = new Map(ordered.map((m) => [m.id, statusOf(m.live).since]));
  const names = new Map(ordered.map((m) => [m.id, m.name]));
  const { areas, approved, approve } = useAreas(lineId, order, layout);

  const selected = !kiosk && place.machine && byId.has(place.machine) ? place.machine : null;
  const areaOf = (machineId: string) => areas.find((a) => a.machine_ids.includes(machineId)) ?? null;
  const area: Area | null = kiosk ? null : selected ? areaOf(selected) : areas.find((a) => a.id === place.area) ?? null;
  const level = selected ? "machine" : area ? "area" : "line";
  const stopped = attention(order, states, since);

  const select = (id: string) => go({ area: areaOf(id)?.id ?? null, machine: id });
  const toArea = (id: string) => go({ area: id, machine: null });
  const props: PictureProps = {
    labels: labelled({ order, states, constraintId, areaIds: area?.machine_ids ?? null, areas: areas.length > 0, selected, phone }),
    areaLabels: level === "line" && !phone ? areas.map((a) => ({ id: a.id, name: a.name, machineIds: a.machine_ids, summary: summarise(a.machine_ids, states) })) : [],
    focus: selected ? [selected] : area?.machine_ids ?? null,
    selected,
    minutes: new Map(ordered.map((m) => [m.id, minutesIn(since.get(m.id) ?? null, now)])),
    onSelect: kiosk ? () => {} : select,
    onArea: kiosk ? () => {} : toArea,
  };
  const strip = (
    <Strip order={order} areas={areas} states={states} constraintId={constraintId} names={names} current={area?.id ?? null}
      onArea={kiosk ? undefined : toArea} />
  );
  if (kiosk) return <div data-line-view data-level="line">{picture?.(props)}{strip}</div>;

  return (
    <div data-line-view data-level={level}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        {level !== "line" && <Button onClick={() => go({ area: null, machine: null })}>← Whole line</Button>}
        <Button variant="primary" disabled={!stopped.length} onClick={() => select(nextProblem(stopped, selected)!)}>
          {selected && stopped.includes(selected) ? "Next problem" : "Go to the problem"}
        </Button>
        <span className="text-sm text-ink-muted" role="status">
          {stopped.length === 0 ? "Nothing is stopped" : stopped.length === 1 ? "1 machine is stopped" : `${stopped.length} machines are stopped`}
        </span>
      </div>
      <div className={cx("grid gap-4", "lg:grid-cols-4")}>
        <div className="min-w-0 lg:col-span-3">
          {picture?.(props)}
          {strip}
          {areas.length > 0 && (
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-ink-muted">
              <span data-areas-status>{approved ? `Areas approved${approved.by ? ` by ${approved.by}` : ""}.` : "Areas suggested from the flow and the layout, not yet approved."}</span>
              <Needs action="plant_settings.lines" hide>
                <Button size="sm" aria-expanded={editing} onClick={() => setEditing(!editing)}>Edit areas</Button>
              </Needs>
            </div>
          )}
          {editing && areas.length > 0 && <AreasEditor areas={areas} order={order} names={names} onApprove={approve} onClose={() => setEditing(false)} />}
        </div>
        <Panel machines={ordered} areas={areas} area={area} selected={selected} constraintId={constraintId} marks={marks} nowMs={now} onSelect={select} phone={phone} />
      </div>
    </div>
  );
}
