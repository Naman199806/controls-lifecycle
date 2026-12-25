"use client";
/** Brief 352: "Copy from another line". Pick a line, check which machine matches which, then use its layout as a start. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Field, Select } from "@/components/ui/primitives";
import { getLine, listLines, listMachines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getVersion, listVersions } from "./api";
import { copyLayout, matchMachines } from "./copy-line";
import { drawingFrom, openVersion } from "./logic";
import { TAP } from "./panel";
import type { Drawing } from "./types";

const makerModel = (m: { oem?: string | null; model?: string | null }) => (m.model ? `${m.oem ?? ""} ${m.model}`.trim() : "");

async function otherLines(lineId: string) {
  const plants = await listPlants();
  const all = await Promise.all(plants.map(async (p) => (await listLines(p.id)).map((l) => ({ id: l.id, name: l.name, plant: p.name }))));
  return all.flat().filter((l) => l.id !== lineId);
}

/** The line's published layout, or its newest draft, with the machines of both lines. */
async function readBoth(from: string, to: string) {
  const [versions, theirs, mine, line] = await Promise.all([listVersions(from), listMachines(from), listMachines(to), getLine(from)]);
  const version = openVersion(versions);
  const source = version === null ? null : drawingFrom((await getVersion(from, version)).layout);
  return { source, theirs, mine, line: line.name };
}

function Matches({ from, lineId, current, onUse }: { from: string; lineId: string; current: Drawing; onUse: (d: Drawing) => void }) {
  const data = useLoad(() => readBoth(from, lineId), [from, lineId]);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={4} label="Reading that line" />;
  const { source, theirs, mine, line } = data.data;
  if (!source?.items.length) return <p className="text-sm text-ink-muted">That line has no layout to copy yet.</p>;
  const drawn = theirs.filter((m) => source.items.some((i) => i.machine_id === m.id));
  const match = { ...matchMachines(drawn, mine), ...chosen };
  const used = new Set(Object.values(match));
  const matched = drawn.filter((m) => match[m.id]).length;
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink">{matched} of {drawn.length} machines matched by name. Check them.</p>
      <ul className="max-h-64 space-y-2 overflow-y-auto">
        {drawn.map((m) => (
          <li key={m.id}>
            <Field label={`${m.name} is`}>
              <Select className={TAP} value={match[m.id]} onChange={(e) => setChosen({ ...match, [m.id]: e.target.value })}>
                <option value="">Leave out</option>
                {mine.filter((t) => t.id === match[m.id] || !used.has(t.id)).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </Select>
            </Field>
          </li>
        ))}
      </ul>
      <p className="text-xs text-ink-muted">This replaces what is on the floor here. Undo brings it back. Copied sizes stay guesses until you confirm them, unless the machine is the same model.</p>
      <Button variant="primary" className={`w-full ${TAP}`} onClick={() => onUse(copyLayout(current, source, match,
        mine.map((m) => ({ id: m.id, name: m.name, model: makerModel(m) })),
        { line, models: new Map(theirs.map((m) => [m.id, makerModel(m)])), newId: () => crypto.randomUUID() }))}>Use this layout</Button>
    </div>
  );
}

export function CopyLine({ lineId, current, onUse }: { lineId: string; current: Drawing; onUse: (d: Drawing) => void }) {
  const lines = useLoad(() => otherLines(lineId), [lineId]);
  const [from, setFrom] = useState("");
  if (lines.error != null) return <ErrorNotice error={lines.error} />;
  if (!lines.data) return <SkeletonRows rows={3} label="Loading lines" />;
  if (!lines.data.length) return <p className="text-sm text-ink-muted">There is no other line to copy from.</p>;
  return (
    <div className="space-y-3">
      <Field label="Line to copy">
        <Select className={TAP} value={from} onChange={(e) => setFrom(e.target.value)}>
          <option value="">Choose a line</option>
          {lines.data.map((l) => <option key={l.id} value={l.id}>{l.plant}: {l.name}</option>)}
        </Select>
      </Field>
      {from && <Matches key={from} from={from} lineId={lineId} current={current} onUse={onUse} />}
    </div>
  );
}
