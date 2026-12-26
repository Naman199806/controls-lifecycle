"use client";
/** Brief 353: two versions drawn over each other with what moved marked, and the same list in words. */
import { useEffect, useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Field, Select } from "@/components/ui/primitives";
import type { Area } from "../line-map/areas";
import { getVersion } from "./api";
import { ChangeList } from "./change-list";
import { bothBounds, compare, nameOf } from "./compare";
import { centre, drawingFrom } from "./logic";
import { TAP } from "./panel";
import type { Drawing, Item, Version } from "./types";
import type { Unit } from "./units";

export const versionTitle = (v: Version) => `Version ${v.version}${v.name ? `: ${v.name}` : ""}${v.current ? " (published now)" : v.status === "draft" ? " (draft)" : ""}`;

const points = (i: Item) => i.footprint.map((p) => p.join(",")).join(" ");

/** The old drawing dashed, the new one solid; what moved has a line from where it was. */
function Overlay({ before, after, changes }: { before: Drawing; after: Drawing; changes: ReturnType<typeof compare> }) {
  const { w, d } = bothBounds(before, after), pad = Math.max(w, d) * 0.02, text = Math.max(w, d) / 70;
  const added = new Set(changes.added.map((c) => c.id)), moved = new Set([...changes.moved, ...changes.altered].map((c) => c.id));
  const marked = [...changes.added.map((c) => c.item), ...changes.moved.map((c) => c.to), ...changes.removed.map((c) => c.item)];
  return (
    <svg data-testid="compare-picture" role="img" aria-label="The two versions drawn over each other" viewBox={`${-pad} ${-pad} ${w + pad * 2} ${d + pad * 2}`}
      className="w-full rounded-md border border-line bg-surface">
      <defs><marker id="moved-to" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" className="fill-accent" /></marker></defs>
      {before.items.filter((i) => i.kind !== "label").map((i) => (
        <polygon key={i.id} data-old points={points(i)} className="fill-none stroke-ink-muted" strokeWidth={1} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
      ))}
      {after.items.filter((i) => i.kind !== "label").map((i) => (
        <polygon key={i.id} data-new data-mark={added.has(i.id) ? "added" : moved.has(i.id) ? "moved" : undefined} points={points(i)} vectorEffect="non-scaling-stroke"
          className={added.has(i.id) ? "fill-accent-soft stroke-accent" : moved.has(i.id) ? "fill-none stroke-accent" : "fill-none stroke-ink"} strokeWidth={added.has(i.id) || moved.has(i.id) ? 2.5 : 1} />
      ))}
      {changes.removed.map(({ item }) => (
        <g key={item.id} data-mark="removed">
          <polygon points={points(item)} className="fill-danger-soft stroke-danger" strokeWidth={2} vectorEffect="non-scaling-stroke" />
          <path d={`M${item.footprint[0]} L${item.footprint[2] ?? item.footprint[0]} M${item.footprint[1]} L${item.footprint[3] ?? item.footprint[1]}`} className="fill-none stroke-danger" strokeWidth={2} vectorEffect="non-scaling-stroke" />
        </g>
      ))}
      {changes.moved.map((m) => {
        const [ax, ay] = centre(m.from.footprint), [bx, by] = centre(m.to.footprint);
        return <line key={m.id} data-arrow x1={ax} y1={ay} x2={bx} y2={by} className="stroke-accent" strokeWidth={2} vectorEffect="non-scaling-stroke" markerEnd="url(#moved-to)" />;
      })}
      {marked.map((i) => {
        const [x, y] = centre(i.footprint);
        return <text key={i.id} x={x} y={y} fontSize={text} textAnchor="middle" dominantBaseline="middle" className="fill-ink">{nameOf(i)}</text>;
      })}
    </svg>
  );
}

export default function CompareView({ lineId, versions, from, to, unit, approved, onClose }: {
  lineId: string; versions: Version[]; from: number; to: number; unit: Unit; approved: readonly Area[]; onClose: () => void;
}) {
  const [pick, setPick] = useState({ from, to });
  const [got, setGot] = useState<{ key: string; before: Drawing; after: Drawing } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const key = `${pick.from}:${pick.to}`;

  useEffect(() => {
    let alive = true;
    Promise.all([getVersion(lineId, pick.from), getVersion(lineId, pick.to)]).then(
      ([a, b]) => { if (alive) setGot({ key, before: drawingFrom(a.layout), after: drawingFrom(b.layout) }); },
      (e) => { if (alive) setError(e); });
    return () => { alive = false; };
  }, [lineId, pick.from, pick.to, key]);

  const changes = got && compare(got.before, got.after, { unit, approved });
  const choose = (label: string, value: number, set: (v: number) => void) => (
    <Field label={label}>
      <Select className={TAP} value={value} onChange={(e) => set(Number(e.target.value))}>
        {versions.map((v) => <option key={v.version} value={v.version}>{versionTitle(v)}</option>)}
      </Select>
    </Field>
  );

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }} title="Compare versions" className="max-w-5xl">
      <div className="space-y-3">
        <div className="grid grid-cols-2 gap-2">
          {choose("Old", pick.from, (v) => setPick((p) => ({ ...p, from: v })))}
          {choose("New", pick.to, (v) => setPick((p) => ({ ...p, to: v })))}
        </div>
        {error != null && <ErrorNotice error={error} />}
        {!got || got.key !== key ? <p role="status" className="text-sm text-ink-muted">Loading the two versions</p> : (
          <>
            <Overlay before={got.before} after={got.after} changes={changes!} />
            <p className="text-xs text-ink-muted">Dashed: the old drawing. Solid: the new one. Highlighted: added or moved. Red with a cross: removed.</p>
            <ChangeList changes={changes!} />
          </>
        )}
      </div>
    </Dialog>
  );
}
