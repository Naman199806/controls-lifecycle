"use client";
/** Plant › Map › 3D (brief 342): the plant's lines in one picture. A line is loaded in full only when it is opened, on
 *  its own 3D page, which has its areas and machines. ?at=plants starts at the plants you may open (301, 316). */
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { arrange } from "../line-map/arrange";
import type { MapState } from "../line-map/state";
import { detectSupport, type Support } from "../line-3d/support";
import { LineList } from "./floor";
import { mapState } from "./logic";
import { plantScene } from "./scene3d";
import { createPlantStage, type PlantStage } from "./stage3d";
import type { LineStateRow, PlantMap } from "./types";

export function PlantList({ plants }: { plants: PlantMap["plants"] }) {
  return (
    <Card className="p-3">
      <h2 className="mb-2 text-sm font-semibold text-ink">Plants you can open</h2>
      <ul aria-label="Plants you can open" className="grid gap-2 sm:grid-cols-2">
        {plants.map((p) => (
          <li key={p.id}>
            <Link href={`/plants/${encodeURIComponent(p.id)}/map?view=3d`} className="flex min-h-14 items-center rounded-md border-2 border-line px-3 text-base font-semibold text-ink hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-focus">
              {p.name}
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function Plant3D({ map, states, lineHref }: {
  map: PlantMap; states: ReadonlyMap<string, LineStateRow>; lineHref: (lineId: string) => string;
}) {
  const [support] = useState<Support>(() => detectSupport());
  const [failed, setFailed] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  const words = useRef<HTMLDivElement>(null);
  const region = useRef<HTMLDivElement>(null);
  const stage = useRef<PlantStage | null>(null);
  const [ready, setReady] = useState(0);
  const [started] = useState(() => performance.now());
  const scene = plantScene(map);
  const drawing = JSON.stringify(scene.lines.map((l) => [l.id, l.x, l.z, l.w, l.d, l.machines.length]));
  const latest = useRef(scene);
  useEffect(() => { latest.current = scene; });

  useEffect(() => {
    if (support === "none") return;
    let gone = false, made: PlantStage | null = null;
    const sizes = new Map<string, { w: number; h: number }>();
    (async () => {
      made = await createPlantStage(host.current!, latest.current, {
        onLost: () => setFailed(true),
        onFrame: (at, _, calls, size) => {
          if (words.current) arrange(words.current, (key) => at.get(key) ?? null, sizes, size, [0, -1, -2, 1, 2]);
          const el = region.current;
          if (!el) return;
          el.dataset.drawCalls = String(calls);
          el.dataset.frames = String(Number(el.dataset.frames ?? 0) + 1);
          el.dataset.drawMs ||= String(Math.round(performance.now() - started));
        },
      });
      if (gone) return made.dispose();
      stage.current = made;
      setReady((n) => n + 1);
    })().catch(() => { if (!gone) setFailed(true); });
    return () => { gone = true; stage.current = null; made?.dispose(); };
  }, [drawing, support, started]);

  const coloured = JSON.stringify(map.lines.map((l) => [l.line_id, mapState(states.get(l.line_id)?.state)]));
  useEffect(() => { stage.current?.colours(new Map(JSON.parse(coloured) as [string, MapState][])); }, [ready, coloured]);

  if (support === "none" || failed) {
    return (
      <div className="space-y-2" data-no-3d>
        <p className="text-sm text-ink">This device cannot draw 3D, so the lines are listed.</p>
        <LineList label="Lines of this plant" lines={map.lines} states={states} />
      </div>
    );
  }
  return (
    <div>
      <div ref={region} data-plant-3d tabIndex={0} role="region"
        aria-label="The plant in 3D. Arrow keys move, plus and minus zoom, 0 resets; Tab goes from line to line."
        onKeyDown={(e) => { if (e.target === e.currentTarget && stage.current?.key(e.key)) e.preventDefault(); }}
        onScroll={(e) => { e.currentTarget.scrollTop = 0; e.currentTarget.scrollLeft = 0; }}
        className="relative touch-none select-none overflow-hidden rounded-lg border border-line bg-surface-sunken"
        style={{ height: "min(70vh, 44rem)", minHeight: 280 }}>
        <div ref={host} className="absolute inset-0 cursor-grab" />
        <div ref={words} className="pointer-events-none absolute inset-0">
          {map.lines.map((l) => (
            <Link key={l.line_id} href={lineHref(l.line_id)} data-map-label={l.line_id} data-line={l.line_id}
              data-priority={mapState(states.get(l.line_id)?.state) === "running" ? 2 : 1}
              data-state={mapState(states.get(l.line_id)?.state)}
              className="pointer-events-auto invisible absolute left-0 top-0 block w-max max-w-40 rounded-md border border-line bg-surface px-2 py-1 text-xs text-ink focus-visible:outline-2 focus-visible:outline-focus">
              <span className="block truncate font-semibold">{l.name}</span>
              <span className="block">{mapState(states.get(l.line_id)?.state) === "nodata" ? "No data" : states.get(l.line_id)!.state}</span>
            </Link>
          ))}
        </div>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button size="sm" aria-label="Zoom in" onClick={() => stage.current?.key("+")}>+</Button>
        <Button size="sm" aria-label="Zoom out" onClick={() => stage.current?.key("-")}>−</Button>
        <Button size="sm" onClick={() => stage.current?.key("0")}>Reset view</Button>
        {!scene.planned && <p className="text-sm text-ink-muted">Some lines have no place on a floor plan, so they stand side by side.</p>}
      </div>
    </div>
  );
}
