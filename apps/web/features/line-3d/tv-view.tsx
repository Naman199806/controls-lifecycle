"use client";
/** /floor?v=tv&l=<line> (brief 342): the line on a floor TV. It turns between the chosen views and jumps to a new stop.
 *  Belts move only on fresh measured readings, as everywhere (brief 341). Read-only; nothing here is tapped to act. */
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { BarePage } from "@/components/shell/bare-page";
import { API_CONFIGURED } from "@/lib/api";
import { attention, labelled } from "../line-map/focus";
import { minutesIn } from "../line-map/label-body";
import { LineBody } from "../line-map/map-page";
import { flowOrder } from "../line-map/areas";
import { statusOf } from "../line-map/state";
import { useAreas } from "../line-map/use-areas";
import { OrderNote } from "../line-map/order-note";
import { sampleCount, useLineMap } from "../line-map/use-line-map";
import { useMapOverlays } from "../map-overlays/use-overlays";
import { useLoad } from "../plants/use-load";
import { kioskLevel, staleWords } from "../offline/kiosk";
import { getViews } from "./api";
import { detectSupport, type Support } from "./support";
import { tvStart, tvStep } from "./tv";
import { useMotion } from "./use-motion";
import { Line3D, type Shot } from "./view3d";

let detected: Support | undefined;
const never = () => () => {};

interface Choice { key: string; name: string; machines: string[] | null; shot: Omit<Shot, "position" | "target"> | Shot }

export function TvView({ lineId, sample }: { lineId: string; sample: string | null }) {
  const { lineName, mock, layout, live, order: doubt, error } = useLineMap(lineId, sampleCount(sample));
  const overlays = useMapOverlays(lineId, live.data?.data.machines.map((m) => m.id) ?? [], mock);
  const support = useSyncExternalStore<Support | null>(never, () => (detected ??= detectSupport()), () => null);
  const [failed, setFailed] = useState(false);
  const stored = layout.data?.layout ?? null;
  const machines = live.data?.data.machines ?? [];
  const motion = useMotion({ lineId, layout: stored, machines: live.data?.data.machines, overlays, mockMachines: mock, weak: support === "weak" });

  const drawn = stored ? flowOrder(stored) : [];
  const order = drawn.filter((id) => machines.some((m) => m.id === id));
  const byId = new Map(machines.map((m) => [m.id, m]));
  const states = new Map(order.map((id) => [id, statusOf(byId.get(id)).state]));
  const since = new Map(order.map((id) => [id, statusOf(byId.get(id)).since]));
  const stopped = attention(order, states, since);
  const { areas } = useAreas(lineId, order, stored);
  const saved = useLoad(() => getViews(lineId), [lineId]);

  const choices: Choice[] = [
    { key: "line", name: "Whole line", machines: null, shot: { view: "orbit" } },
    ...areas.map((a): Choice => ({ key: `area:${a.id}`, name: a.name, machines: a.machine_ids, shot: { view: "orbit" } })),
    ...(saved.data ?? []).map((v): Choice => ({
      key: `view:${v.id}`, name: v.name, machines: null,
      shot: { view: v.view, position: v.position as [number, number, number], target: v.target as [number, number, number] },
    })),
  ];
  const store = `racklore.line3d.tv.${lineId}`;
  const [picked, setPicked] = useState<string[] | null>(() => {
    try { return JSON.parse(window.localStorage.getItem(store) ?? "null") as string[] | null; } catch { return null; }
  });
  const chosen = choices.filter((c) => (picked ? picked.includes(c.key) : true));
  const toggle = (key: string) => {
    const next = chosen.some((c) => c.key === key) ? chosen.filter((c) => c.key !== key).map((c) => c.key) : [...chosen.map((c) => c.key), key];
    setPicked(next);
    try { window.localStorage.setItem(store, JSON.stringify(next)); } catch { /* storage is off */ }
  };

  const [tv, setTv] = useState(() => tvStart(Date.now()));
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  // Worked out while drawing, once the machines have been read: a stop already there when the screen opens is not new.
  const seen = `${now}|${chosen.length}|${stopped.join()}`;
  const [stepped, setStepped] = useState("");
  if (live.data && stored && seen !== stepped) {
    setStepped(seen);
    setTv(tvStep(tv, now, { views: chosen.length, stopped }));
  }

  const jump = tv.jump && order.includes(tv.jump) ? tv.jump : null;
  const current = chosen[tv.index] ?? choices[0];
  // A new object only when what is looked at changes: that is when the camera moves.
  const shotKey = JSON.stringify(jump ? null : current.shot);
  const shot = useMemo(() => (shotKey === "null" ? null : JSON.parse(shotKey) as Shot), [shotKey, tv.since]); // eslint-disable-line react-hooks/exhaustive-deps
  const focus = jump ? [jump] : current.machines;
  const level = kioskLevel({ online: live.error == null, fetchedAt: live.updatedAt, now });
  const jumped = jump ? byId.get(jump) : null;

  return (
    <main data-bare-page data-tv data-tv-showing={jump ? `stop:${jump}` : current.key} className="fixed inset-0 z-40 flex flex-col gap-2 overflow-hidden bg-canvas p-4 text-ink">
      <BarePage />
      {/* Sample data carries a badge in the top corner: keep the view's name clear of it. */}
      <div className={API_CONFIGURED ? "flex flex-wrap items-baseline justify-between gap-2" : "flex flex-wrap items-baseline justify-between gap-2 pr-28"}>
        <h1 className="text-2xl font-semibold">{lineName || "Loading line"}{!API_CONFIGURED && " · sample data"}</h1>
        <p role="status" className="text-xl font-semibold">{jumped ? `New stop: ${jumped.name}` : current.name}</p>
      </div>
      {live.updatedAt != null && level !== "live" && <p role="alert" className="text-sm font-semibold text-danger">{staleWords("stale", new Date(live.updatedAt).toISOString())}</p>}
      <OrderNote order={doubt} machines={live.data?.data.machines ?? []} />
      {!live.data || !stored || !support ? <p className="text-xl">{error != null ? "No signal. This screen keeps trying." : "Loading the line."}</p>
        : support === "none" || failed ? <div className="min-h-0 flex-1 overflow-auto"><LineBody layout={stored} live={live.data.data} constraintId={live.data.constraintId} id={lineId} kiosk /></div>
          : (
            <div className="min-h-0 flex-1">
              <Line3D lineId={lineId} layout={stored} machines={machines} constraintId={live.data.constraintId} marks={overlays.marks}
                moving={motion.moving} light={support === "weak"} onFail={() => setFailed(true)} fill shot={shot}
                labels={labelled({ order, states, constraintId: live.data.constraintId, areaIds: focus, areas: areas.length > 0, selected: jump, phone: false })}
                areaLabels={[]} focus={focus} selected={jump} minutes={new Map(order.map((id) => [id, minutesIn(since.get(id) ?? null, now)]))}
                onSelect={() => {}} onArea={() => {}} />
            </div>
          )}
      <details className="text-sm">
        <summary className="min-h-11 cursor-pointer content-center text-ink-muted">Views on this screen ({chosen.length})</summary>
        <fieldset className="flex flex-wrap gap-x-4">
          <legend className="sr-only">Views the screen turns between</legend>
          {choices.map((c) => (
            <label key={c.key} className="flex min-h-11 items-center gap-2">
              <input type="checkbox" checked={chosen.some((x) => x.key === c.key)} onChange={() => toggle(c.key)} />{c.name}
            </label>
          ))}
        </fieldset>
      </details>
    </main>
  );
}
