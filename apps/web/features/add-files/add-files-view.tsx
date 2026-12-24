"use client";
/**
 * Brief 329: drop any file. It says what the file is (fixed rules), which screen reads it, asks what that screen needs
 * to know (which line or machine, and whether a differently spelled name is the same one), and takes the file there.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { Button, Card, CardHeader, cx, Field, PageHeader, Select } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { detectKind, FILE_KINDS, hrefFor, kindOf, namesIn, suggestByName, type Ids, type KindKey } from "./detect";
import { offer, SLOT_OF } from "./handoff";
import { NameQuestions } from "./name-questions";

interface Item { id: string; file: File; kind: KindKey | ""; why: string; head: string; ids: Ids; sent: boolean }

/** The list outlives the trip to a screen and back, within this tab only. */
let kept: Item[] = [];
const HEAD = 2 * 1024 * 1024;

async function loadPlaces() {
  const plants = await listPlants();
  const lines = (await Promise.all(plants.map((p) => listLines(p.id)))).flat();
  const machines = (await Promise.all(lines.map(async (l) => (await listMachines(l.id)).map((m) => ({ id: m.id, name: m.name, line: l }))))).flat();
  return { plants, lines, machines };
}

export function AddFilesView() {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [items, setItems] = useState<Item[]>(kept);
  const [over, setOver] = useState(false);
  const places = useLoad(loadPlaces, []);
  const update = (next: (all: Item[]) => Item[]) => setItems((all) => (kept = next(all)));
  const patch = (id: string, part: Partial<Item>) => update((all) => all.map((i) => (i.id === id ? { ...i, ...part } : i)));

  async function add(files: FileList | null) {
    for (const file of Array.from(files ?? [])) {
      const head = await file.slice(0, HEAD).text();
      const got = detectKind(file.name, head);
      const id = `${file.name}:${file.size}:${file.lastModified}`;
      update((all) => [...all.filter((i) => i.id !== id), { id, file, head, kind: got?.kind ?? "", why: got?.why ?? "", ids: {}, sent: false }]);
    }
    if (input.current) input.current.value = "";
  }

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <PageHeader title="Add your files"
        description="Drop any export from your plant. Fixed rules say what it is and which screen reads it. Nothing is written back to the plant." />
      <Card className="px-4 py-4">
        <div role="button" tabIndex={0} aria-label="Drop files here or browse your computer"
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); void add(e.dataTransfer.files); }}
          onClick={() => input.current?.click()}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
          className={cx("flex min-h-32 cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-6 text-center focus-visible:outline-2 focus-visible:outline-accent",
            over ? "border-accent bg-accent-soft" : "border-line-strong bg-surface-sunken")}>
          <p className="text-base font-semibold text-ink">Drop files here</p>
          <p className="text-sm text-ink-muted">or browse your computer. PLC, robot, MES, CMMS, storeroom, process, HMI, PM, manual, 3D model, floor plan.</p>
        </div>
        <input ref={input} type="file" multiple className="hidden" aria-label="Your files" onChange={(e) => void add(e.target.files)} />
      </Card>
      {places.error != null && <ErrorNotice error={places.error} />}
      <ul aria-label="Your files" className="space-y-3">
        {items.map((i) => (
          <li key={i.id}>
            <FileRow item={i} places={places.data} onChange={(part) => patch(i.id, part)}
              onRemove={() => update((all) => all.filter((x) => x.id !== i.id))}
              onOpen={(ids) => {
                offer(SLOT_OF[i.kind as KindKey], i.file);
                patch(i.id, { sent: true });
                router.push(hrefFor(i.kind as KindKey, ids));
              }} />
          </li>
        ))}
      </ul>
    </div>
  );
}

type Places = Awaited<ReturnType<typeof loadPlaces>>;

function FileRow({ item, places, onChange, onRemove, onOpen }: {
  item: Item; places: Places | null; onChange: (p: Partial<Item>) => void; onRemove: () => void; onOpen: (ids: Ids) => void;
}) {
  const kind = item.kind ? kindOf(item.kind) : null;
  const names = item.kind ? namesIn(item.kind, item.head) : { lines: [], machines: [] };
  const plants = places?.plants ?? [], lines = places?.lines ?? [], machines = places?.machines ?? [];
  // What the person chose, or the only or evident one.
  const only = <T extends { id: string }>(all: T[]) => (all.length === 1 ? all[0].id : undefined);
  const machine = item.ids.machine ?? suggestByName(item.file.name, machines) ?? only(machines);
  const line = item.ids.line ?? suggestByName(item.file.name, lines) ?? only(lines)
    ?? (kind?.needs === "line" ? lines.find((l) => names.lines.includes(l.name))?.id : undefined) ?? lines[0]?.id;
  const plant = item.ids.plant ?? only(plants) ?? plants[0]?.id;
  const ids = { plant, line, machine };
  const missing = !kind || (kind.needs !== "none" && !ids[kind.needs]);
  return (
    <Card>
      <CardHeader title={item.file.name}
        subtitle={kind ? <>{kind.label}{item.why ? `: ${item.why}` : ""}. Read by {kind.screen}.</>
          : "The rules cannot tell what this is. Expected one of the kinds below: choose it if it is one."}
        actions={<Button size="sm" variant="ghost" onClick={onRemove}>Remove</Button>} />
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="What it is">
            <Select className="h-10 w-64" value={item.kind} onChange={(e) => onChange({ kind: e.target.value as KindKey | "", why: "" })}>
              <option value="">Choose what it is</option>
              {FILE_KINDS.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
            </Select>
          </Field>
          {kind?.needs === "machine" && (
            <Field label="Machine">
              <Select className="h-10 w-56" value={machine ?? ""} onChange={(e) => onChange({ ids: { ...item.ids, machine: e.target.value } })}>
                <option value="">Choose a machine</option>
                {machines.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.line.name})</option>)}
              </Select>
            </Field>
          )}
          {kind?.needs === "line" && (
            <Field label="Line">
              <Select className="h-10 w-56" value={line ?? ""} onChange={(e) => onChange({ ids: { ...item.ids, line: e.target.value } })}>
                <option value="">Choose a line</option>
                {lines.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </Select>
            </Field>
          )}
          {kind?.needs === "plant" && plants.length > 1 && (
            <Field label="Plant">
              <Select className="h-10 w-56" value={plant ?? ""} onChange={(e) => onChange({ ids: { ...item.ids, plant: e.target.value } })}>
                {plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
            </Field>
          )}
          <Button variant="primary" className="h-10" disabled={missing || !places} onClick={() => onOpen(ids)}>
            {item.sent ? "Open again" : "Continue"}
          </Button>
        </div>
        {kind && places && kind.needs !== "none" && !ids[kind.needs] && (
          <p className="text-sm text-ink-muted">
            This file goes to a {kind.needs}, and there is none to choose yet. <Link className="text-accent-strong underline" href="/plants">Create one</Link>, or add the floor plan or asset register first.
          </p>
        )}
        {names.lines.length > 0 && <NameQuestions kind="line" names={names.lines} />}
        {names.machines.length > 0 && <NameQuestions kind="machine" names={names.machines} />}
      </div>
    </Card>
  );
}
