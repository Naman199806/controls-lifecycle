"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import {
  Badge, Button, Card, CardHeader, CatalogNo, EmptyState, Field, Input, PageHeader, Select, Skeleton, Stat, StatusPill, Table, Td, Th, cx,
} from "@/components/ui/primitives";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { buildPack, exportPackPdf, getSensorOptions, getSpareIo } from "./api";
import {
  STATUS_LABEL, bomLabel, connectorLabel, defaultTagName, lcFirst, emptyTyped, firstChannel, firstOnCard, inputCards, outputFits, outputLabel,
  packRequest, shelfText, tagNameProblem, toBuy, typedSensor, wireHex, type TypedForm,
} from "./logic";
import { scenarioFrom } from "./mock";
import type { ChannelStatus, IoCard, PackRequest, RetrofitPack, SensorChoice, SensorOutput, SensorConnector, Wire } from "./types";

const enc = encodeURIComponent;

const PRINT_CSS = `
@page { size: landscape; margin: 12mm; }
@media print {
  [data-shell-chrome], [data-print-hide] { display: none !important; }
  html, body { background: #fff !important; }
  main#main { max-width: none !important; padding: 0 !important; }
  [data-pack] section { break-inside: avoid; box-shadow: none !important; }
}`;

type Phase<T> = { state: "idle" } | { state: "loading" } | { state: "error"; error: unknown } | { state: "done"; data: T };

function MachineTabs({ machineId }: { machineId: string }) {
  const tab = "inline-flex h-10 items-center border-b-2 px-3 text-sm font-medium md:h-9";
  const other = cx(tab, "border-transparent text-ink-muted hover:text-ink");
  return (
    <nav aria-label="Machine sections" data-print-hide className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
      <Link href={`/machines/${enc(machineId)}`} className={other}>Overview</Link>
      <Link href={`/machines/${enc(machineId)}/manuals`} className={other}>Manuals</Link>
      <Link href={`/machines/${enc(machineId)}/troubleshoot`} className={other}>Troubleshoot</Link>
      <Link href={`/machines/${enc(machineId)}/retrofit`} aria-current="page" className={cx(tab, "border-accent text-ink")}>Retrofit</Link>
    </nav>
  );
}

const STATUS_CLASS: Record<ChannelStatus, string> = {
  free: "border-success bg-success-soft text-success",
  used: "border-line bg-surface-sunken text-ink-faint",
  verify: "border-info bg-info-soft text-ink",
};

/** One chip per channel: number + status in text, so colour is never the only signal. */
function ChannelMap({ card, selected, onPick }: { card: IoCard; selected: number | null; onPick: (ch: number) => void }) {
  return (
    <ul className="grid grid-cols-4 gap-1.5 sm:grid-cols-8" aria-label={`Channels on ${card.name}`}>
      {card.channel_list.map((ch) => {
        const pickable = ch.status !== "used";
        const label = `Channel ${ch.channel}: ${STATUS_LABEL[ch.status]}${ch.used_by.length ? ` (${ch.used_by.join("; ")})` : ""}`;
        return (
          <li key={ch.channel}>
            <button type="button" disabled={!pickable} onClick={() => onPick(ch.channel)} title={`${ch.address} · ${ch.reason}`}
              aria-label={label} aria-pressed={selected === ch.channel}
              className={cx("flex h-11 w-full flex-col items-center justify-center rounded-md border text-xs tabular-nums md:h-10",
                STATUS_CLASS[ch.status], pickable ? "hover:border-accent" : "cursor-not-allowed",
                selected === ch.channel && "ring-2 ring-accent ring-offset-1")}>
              <span className="font-mono font-semibold">{ch.channel}</span>
              <span className="text-[10px] leading-none">{ch.status === "verify" ? "verify" : ch.status === "used" ? "in use" : "free"}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** The wiring sketch drawn from the pack's wire list (same data the API renders to SVG and PDF). */
function Sketch({ pack }: { pack: RetrofitPack }) {
  const rows = pack.sketch.wires;
  const pitch = 46;
  const top = 40;
  const h = top + rows.length * pitch + 10;
  return (
    <div className="overflow-x-auto">
      <svg viewBox={`0 0 860 ${h}`} className="min-w-[640px] w-full" role="img" aria-label={`Wiring sketch: ${pack.sketch.sensor_label} to ${pack.sketch.address}`}>
        <text x="20" y="20" className="fill-ink-muted text-[12px] font-semibold">Sensor</text>
        <text x="330" y="20" className="fill-ink-muted text-[12px] font-semibold">New terminals</text>
        <text x="500" y="20" className="fill-ink-muted text-[12px] font-semibold">Goes to</text>
        <rect x="20" y={top - 8} width="230" height={rows.length * pitch} rx="6" className="fill-surface-sunken stroke-line" />
        <text x="32" y={top + 12} className="fill-ink font-mono text-[12px] font-semibold">{pack.sensor.catalog_number}</text>
        <text x="32" y={top + 28} className="fill-ink-muted text-[11px]">{outputLabel(pack.sensor.output)} · {connectorLabel(pack.sensor.connector)}</text>
        {rows.map((w: Wire, i) => {
          const y = top + 38 + i * pitch;
          const col = wireHex(w.colour_code);
          return (
            <g key={`${w.colour_code}-${i}`}>
              <circle cx="250" cy={y} r="6" fill={col} className="stroke-ink" strokeWidth="1" />
              <text x="236" y={y + 4} textAnchor="end" className="fill-ink font-mono text-[11px]">{w.pin != null ? `pin ${w.pin}` : "core"} {w.colour_code}</text>
              {w.terminal ? (
                <>
                  <line x1="256" y1={y} x2="330" y2={y} stroke={col} strokeWidth="4" />
                  <rect x="330" y={y - 13} width="110" height="26" rx="4" className="fill-surface stroke-ink" />
                  <text x="385" y={y + 4} textAnchor="middle" className="fill-ink font-mono text-[12px] font-semibold">{w.terminal}</text>
                  <line x1="440" y1={y} x2="500" y2={y} stroke={col} strokeWidth="4" />
                  <text x="508" y={y - 2} className={cx("fill-ink text-[12px]", w.purpose === "Signal" && "font-mono font-semibold")}>{w.destination}</text>
                  <text x="508" y={y + 13} className="fill-ink-muted text-[10px]">{w.purpose} · {w.colour}{w.note ? ` · ${w.note}` : ""}</text>
                </>
              ) : (
                <>
                  <line x1="256" y1={y} x2="300" y2={y} stroke={col} strokeWidth="4" strokeDasharray="6 4" />
                  <text x="308" y={y + 4} className="fill-ink-muted text-[11px]">{w.purpose}: {w.note}</text>
                </>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function SensorPicker({ sensors, sensor, setSensor, output, setOutput }: {
  sensors: SensorChoice[]; sensor: string; setSensor: (v: string) => void; output: SensorOutput | ""; setOutput: (v: SensorOutput) => void;
}) {
  const chosen = sensors.find((s) => s.catalog_number === sensor);
  const groups = useMemo(() => {
    const g = new Map<string, SensorChoice[]>();
    for (const s of sensors) g.set(s.category, [...(g.get(s.category) ?? []), s]);
    return [...g.entries()];
  }, [sensors]);
  return (
    <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
      <Field label="Sensor (from the spec catalog)">
        <Select value={sensor} onChange={(e) => setSensor(e.target.value)}>
          {groups.map(([cat, items]) => (
            <optgroup key={cat} label={cat.replace("_", " ")}>
              {items.map((s) => <option key={s.catalog_number} value={s.catalog_number}>{s.catalog_number} · {s.manufacturer} · {s.description}</option>)}
            </optgroup>
          ))}
        </Select>
      </Field>
      <Field label="Output to wire">
        <Select value={output} onChange={(e) => setOutput(e.target.value as SensorOutput)} disabled={!chosen}>
          {chosen?.outputs.map((o) => <option key={o} value={o}>{outputLabel(o)}</option>)}
        </Select>
      </Field>
    </div>
  );
}

function TypedSensorForm({ form, setForm, outputs, connectors }: {
  form: TypedForm; setForm: (f: TypedForm) => void; outputs: SensorOutput[]; connectors: SensorConnector[];
}) {
  const set = (k: keyof TypedForm, v: string) => setForm({ ...form, [k]: v });
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Catalog number"><Input value={form.catalog_number} onChange={(e) => set("catalog_number", e.target.value)} className="font-mono" /></Field>
      <Field label="Manufacturer"><Input value={form.manufacturer} onChange={(e) => set("manufacturer", e.target.value)} placeholder="Full name, e.g. SICK AG" /></Field>
      <Field label="Description"><Input value={form.description} onChange={(e) => set("description", e.target.value)} /></Field>
      <Field label="Output">
        <Select value={form.output} onChange={(e) => set("output", e.target.value)}>
          {outputs.map((o) => <option key={o} value={o}>{outputLabel(o)}</option>)}
        </Select>
      </Field>
      <Field label="Connector">
        <Select value={form.connector} onChange={(e) => set("connector", e.target.value)}>
          {connectors.map((c) => <option key={c} value={c}>{connectorLabel(c)}</option>)}
        </Select>
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Supply min (V)"><Input inputMode="decimal" value={form.supply_min} onChange={(e) => set("supply_min", e.target.value)} /></Field>
        <Field label="Supply max (V)"><Input inputMode="decimal" value={form.supply_max} onChange={(e) => set("supply_max", e.target.value)} /></Field>
      </div>
    </div>
  );
}

function PackResult({ pack, onExport, exporting }: { pack: RetrofitPack; onExport: () => void; exporting: Phase<string> }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try { await navigator.clipboard.writeText(pack.plc_note.text); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch {}
  }
  return (
    <div data-pack className="space-y-4">
      <div role="note" className="rounded-lg border border-accent bg-accent-soft px-4 py-3">
        <p className="text-sm font-semibold text-ink">{pack.header}</p>
        <p className="mt-0.5 text-xs text-ink-muted">{pack.sketch.terminal_note}</p>
      </div>
      {pack.warnings.length > 0 && (
        <ul className="space-y-1 rounded-lg border border-danger bg-danger-soft px-4 py-3 text-sm text-ink" aria-label="Warnings">
          {pack.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}

      <Card>
        <CardHeader title="Wiring sketch" subtitle={pack.sketch.card_label}
          actions={<div data-print-hide className="flex gap-2">
            <Button size="sm" variant="primary" onClick={onExport} disabled={exporting.state === "loading"}>
              {exporting.state === "loading" ? "Exporting…" : "Export PDF"}
            </Button>
          </div>} />
        <div className="space-y-3 px-4 py-3">
          {exporting.state === "error" && <ErrorNotice error={exporting.error} />}
          <Sketch pack={pack} />
          <ul className="space-y-1 text-sm">
            <li><span className="font-medium">Power:</span> {pack.sketch.power_note}</li>
            <li><span className="font-medium">Fusing:</span> {pack.sketch.fusing_note}</li>
            {pack.sketch.notes.filter((n) => n !== pack.sketch.terminal_note).map((n) => <li key={n}>{n}</li>)}
          </ul>
        </div>
      </Card>

      <Card>
        <CardHeader title="Rule verdict" subtitle="Fixed rules with cited sources: output type against the card, supply voltage." />
        <ul className="divide-y divide-line">
          {pack.checks.map((c) => (
            <li key={c.rule} className="flex flex-col gap-1 px-4 py-3 sm:flex-row sm:items-start sm:gap-3">
              <span className="self-start"><Badge tone={c.passed ? "success" : "danger"}>{c.passed ? "Pass" : "Fail"}</Badge></span>
              <div className="min-w-0">
                <p className="text-sm"><span className="font-medium">{c.label}:</span> {c.detail}</p>
                <p className="mt-0.5 break-words text-xs text-ink-muted">Source: {c.source}</p>
              </div>
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <CardHeader title="Bill of materials" subtitle="What is already on the shelf comes from this plant's storerooms. A person confirms parts before ordering." />
        <div className="hidden md:block">
          <Table>
            <thead><tr><Th>Item</Th><Th>Catalog number</Th><Th>Description</Th><Th className="text-right">Qty</Th><Th>On the shelf</Th><Th className="text-right">To buy</Th><Th>Lifecycle</Th></tr></thead>
            <tbody>
              {pack.bom.map((b) => (
                <tr key={b.item}>
                  <Td className="whitespace-nowrap">{bomLabel(b.item)}</Td>
                  <Td><CatalogNo>{b.catalog_number}</CatalogNo><div className="text-xs text-ink-muted">{b.manufacturer}</div></Td>
                  <Td>
                    <div>{b.description}</div>
                    {b.note && <div className="text-xs text-ink-muted">{b.note}</div>}
                    {b.make_option && <Link href={b.make_option} className="text-xs font-medium text-accent-strong hover:underline">Make it with the bracket generator</Link>}
                  </Td>
                  <Td className="text-right tabular-nums">{b.qty}</Td>
                  <Td className="text-sm">{shelfText(b)}</Td>
                  <Td className="text-right tabular-nums">{toBuy(b)}</Td>
                  <Td><StatusPill status={b.lifecycle_status} /><div className="mt-0.5 text-xs text-ink-faint">from {b.lifecycle_from}</div></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
        <ul className="divide-y divide-line md:hidden">
          {pack.bom.map((b) => (
            <li key={b.item} className="space-y-1 px-4 py-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium">{bomLabel(b.item)} × {b.qty}</span>
                <StatusPill status={b.lifecycle_status} />
              </div>
              <CatalogNo>{b.catalog_number}</CatalogNo>
              <p className="text-sm">{b.description}</p>
              <p className="text-xs text-ink-muted">{shelfText(b)} · to buy {toBuy(b)}</p>
              {b.make_option && <Link href={b.make_option} className="inline-flex h-10 items-center text-sm font-medium text-accent-strong">Make it with the bracket generator</Link>}
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <CardHeader title="PLC change note" subtitle="Documentation only: not a download. Add it by hand after the wiring is checked."
          actions={<Button size="sm" variant="ghost" onClick={copy} data-print-hide>{copied ? "Copied" : "Copy text"}</Button>} />
        <div className="px-4 py-3">
          <Badge tone="info">Documentation only</Badge>
          <pre className="mt-2 overflow-x-auto rounded-md bg-surface-sunken p-3 font-mono text-xs leading-relaxed text-ink">{pack.plc_note.text}</pre>
        </div>
      </Card>

      <Card>
        <CardHeader title="Sources" />
        <ol className="list-decimal space-y-1 px-8 py-3 text-xs text-ink-muted">
          {pack.sketch.citations.map((c) => <li key={c} className="break-words">{c}</li>)}
        </ol>
        {pack.synthetic_data && <p className="px-4 pb-3 text-xs text-ink-faint">Card and accessory data are synthetic until the real catalog import lands.</p>}
      </Card>
    </div>
  );
}

/** /machines/[id]/retrofit: which input is free, how a new sensor is wired, and what to buy. */
export function RetrofitView({ machineId, mock }: { machineId: string; mock?: string | null }) {
  const scenario = scenarioFrom(mock);
  const ctx = useLoad(async () => {
    const machine = await getMachine(machineId);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [machineId]);
  const machineName = ctx.data?.machine.name ?? "";
  const io = useLoad(() => (ctx.data ? getSpareIo(machineId, machineName, scenario) : new Promise<never>(() => {})), [machineId, machineName, scenario]);
  const sensors = useLoad(() => getSensorOptions(scenario), [scenario]);

  const [mode, setMode] = useState<"catalog" | "typed">("catalog");
  const [sensorPicked, setSensorPicked] = useState<string | null>(null);
  const [outputPicked, setOutputPicked] = useState<SensorOutput | null>(null);
  const [typed, setTyped] = useState<TypedForm>(emptyTyped);
  const [cardPicked, setCardPicked] = useState<string | null>(null);
  const [channelPicked, setChannelPicked] = useState<number | null>(null);
  const [tagName, setTagName] = useState("");
  const [pack, setPack] = useState<Phase<RetrofitPack>>(scenario === "loading" ? { state: "loading" } : { state: "idle" });
  const [lastReq, setLastReq] = useState<PackRequest | null>(null);
  const [exporting, setExporting] = useState<Phase<string>>({ state: "idle" });

  const sensorList = sensors.data?.sensors ?? [];
  const sensorValue = sensorPicked ?? sensorList[0]?.catalog_number ?? "";
  const chosenSensor = sensorList.find((s) => s.catalog_number === sensorValue);
  const outputValue: SensorOutput | "" = mode === "typed" ? typed.output
    : (outputPicked && chosenSensor?.outputs.includes(outputPicked) ? outputPicked : chosenSensor?.outputs[0] ?? "");

  const cards = useMemo(() => inputCards(io.data?.cards ?? []), [io.data]);
  const suggestion = useMemo(() => firstChannel(cards, outputValue || null), [cards, outputValue]);
  const cardValue = cardPicked ?? suggestion?.card ?? cards[0]?.name ?? "";
  const card = cards.find((c) => c.name === cardValue);
  const channelValue = channelPicked != null && card?.channel_list[channelPicked]?.status !== "used" ? channelPicked
    : (suggestion?.card === cardValue ? suggestion.channel : card ? firstOnCard(card) : null);
  const channel = card && channelValue != null ? card.channel_list[channelValue] : null;
  const fits = card && outputValue ? outputFits(card.signal, card.wiring, outputValue) : true;

  const typedCheck = typedSensor(typed);
  const tagProblem = tagNameProblem(tagName);
  const sensorReady = mode === "catalog" ? !!chosenSensor && !!outputValue : !typedCheck.error;
  const canBuild = !!card && channel != null && sensorReady && !tagProblem;

  async function build() {
    if (!card || channel == null) return;
    const s = mode === "catalog" ? { catalog: sensorValue, output: outputValue as SensorOutput } : typedCheck.sensor!;
    const req = packRequest(card.name, channel.channel, s, tagName);
    setLastReq(req);
    setExporting({ state: "idle" });
    setPack({ state: "loading" });
    try {
      setPack({ state: "done", data: await buildPack(machineId, machineName, req) });
    } catch (error) {
      setPack({ state: "error", error });
    }
  }

  async function exportPdf() {
    if (!lastReq) return;
    setExporting({ state: "loading" });
    try { setExporting({ state: "done", data: await exportPackPdf(machineId, lastReq) }); } catch (error) { setExporting({ state: "error", error }); }
  }

  if (ctx.error) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} />;
  const { machine, line, plant } = ctx.data;

  return (
    <div className="mx-auto max-w-[1400px]">
      <style>{PRINT_CSS}</style>
      <div data-print-hide>
        <Breadcrumbs items={[
          { label: "Plants", href: "/plants" },
          { label: plant.name, href: `/plants/${enc(plant.id)}` },
          { label: line.name, href: `/lines/${enc(line.id)}` },
          { label: machine.name, href: `/machines/${enc(machine.id)}` },
          { label: "Retrofit" },
        ]} />
      </div>
      <PageHeader title={machine.name} eyebrow={<>{line.name} · {plant.name}</>}
        description="Add a sensor: find a free PLC input in the imported program, draft the wiring and list what to buy. Read-only: nothing is written to the controller." />
      <MachineTabs machineId={machine.id} />

      {io.error ? <ErrorNotice error={io.error} /> : !io.data ? (
        <div className="space-y-4" aria-busy="true">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20" />)}</div>
          <SkeletonRows rows={6} />
        </div>
      ) : io.data.cards.length === 0 ? (
        <EmptyState title="No I/O cards on file for this machine"
          body="Upload the machine's PLC program (an L5X export lists cards, tags and aliases) to find free inputs."
          action={<Link href={`/machines/${enc(machine.id)}`} className="text-sm font-medium text-accent-strong hover:underline">Upload a PLC program</Link>} />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-4" data-print-hide>
            <div className="grid grid-cols-3 gap-3">
              <Stat label="Free channels" value={io.data.counts.free} />
              <Stat label="Verify on site" value={io.data.counts.verify} tone={io.data.counts.verify ? "accent" : undefined} />
              <Stat label="In use" value={io.data.counts.used} />
            </div>

            <Card>
              <CardHeader title="1. Sensor" subtitle={sensors.data?.synthetic_catalog ? "Spec catalog (synthetic)" : "Spec catalog"}
                actions={<div className="flex gap-1" role="group" aria-label="Sensor source">
                  <Button size="sm" variant={mode === "catalog" ? "secondary" : "ghost"} aria-pressed={mode === "catalog"} onClick={() => setMode("catalog")}>From catalog</Button>
                  <Button size="sm" variant={mode === "typed" ? "secondary" : "ghost"} aria-pressed={mode === "typed"} onClick={() => setMode("typed")}>Type it in</Button>
                </div>} />
              <div className="px-4 py-3">
                {sensors.error ? <ErrorNotice error={sensors.error} /> : !sensors.data ? <Skeleton className="h-10" /> : mode === "catalog" ? (
                  <SensorPicker sensors={sensorList} sensor={sensorValue} setSensor={(v) => { setSensorPicked(v); setOutputPicked(null); setCardPicked(null); setChannelPicked(null); }}
                    output={outputValue} setOutput={(v) => { setOutputPicked(v); setCardPicked(null); setChannelPicked(null); }} />
                ) : (
                  <>
                    <TypedSensorForm form={typed} setForm={(f) => { setTyped(f); if (f.output !== typed.output) { setCardPicked(null); setChannelPicked(null); } }}
                      outputs={sensors.data.outputs} connectors={sensors.data.connectors} />
                    {typedCheck.error && typed.catalog_number && <p className="mt-2 text-xs text-danger">{typedCheck.error}</p>}
                  </>
                )}
              </div>
            </Card>

            <Card>
              <CardHeader title="2. Card and channel"
                subtitle={suggestion ? <>Suggested: <span className="font-mono">{suggestion.card} · {suggestion.address}</span>{suggestion.status === "verify" ? " (verify on site)" : ""}</> : "No free channel fits this output."} />
              <div className="space-y-3 px-4 py-3">
                <Field label="I/O card">
                  <Select value={cardValue} onChange={(e) => { setCardPicked(e.target.value); setChannelPicked(null); }}>
                    {cards.map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name} · {c.catalog_number} · {c.free} free{c.verify ? `, ${c.verify} to verify` : ""}
                      </option>
                    ))}
                  </Select>
                </Field>
                {card && (
                  <>
                    <p className="text-xs text-ink-muted">{card.description} · {card.wiring_label} · {card.voltage}
                      {card.evidence === "none" && " · No tag data: every channel is verify on site."}</p>
                    {!fits && outputValue && <p className="rounded-md bg-danger-soft px-3 py-2 text-xs text-danger">{outputLabel(outputValue)} does not fit a {lcFirst(card.wiring_label)}. The rule check will fail.</p>}
                    <ChannelMap card={card} selected={channelValue} onPick={setChannelPicked} />
                    {channel && (
                      <p className="text-xs text-ink-muted">
                        <span className="font-mono text-ink">{channel.address}</span> · {STATUS_LABEL[channel.status]} · {channel.reason}
                      </p>
                    )}
                  </>
                )}
                <Field label="Tag name (optional)" hint={tagProblem ?? `Default: ${card && channel ? defaultTagName(card.name, channel.channel) : "New_Sensor_…"}`}>
                  <Input value={tagName} onChange={(e) => setTagName(e.target.value)} className="font-mono" aria-invalid={!!tagProblem} />
                </Field>
                <Button variant="primary" className="w-full" disabled={!canBuild || pack.state === "loading"} onClick={build}>
                  {pack.state === "loading" ? "Building…" : "Build retrofit pack"}
                </Button>
              </div>
            </Card>

            {io.data.unknown_modules.length > 0 && (
              <Card>
                <CardHeader title="Modules not listed" subtitle="Not I/O cards, or not on file yet: their channels are not shown." />
                <ul className="divide-y divide-line">
                  {io.data.unknown_modules.map((u) => (
                    <li key={u.name} className="flex items-center justify-between gap-2 px-4 py-2 text-sm"><span>{u.name}</span><CatalogNo>{u.catalog_number}</CatalogNo></li>
                  ))}
                </ul>
              </Card>
            )}
            <p className="text-xs text-ink-faint">{io.data.note} Read from: {io.data.source}.</p>
          </div>

          <div className="min-w-0">
            {pack.state === "idle" && (
              <EmptyState title="Choose a sensor and a channel"
                body="The pack shows a wiring sketch with cited rule checks, a bill of materials with what is on your shelf, and a PLC change note to add by hand." />
            )}
            {pack.state === "loading" && <div className="space-y-4" aria-busy="true"><Skeleton className="h-16" /><Skeleton className="h-72" /><Skeleton className="h-48" /></div>}
            {pack.state === "error" && <ErrorNotice error={pack.error} />}
            {pack.state === "done" && <PackResult pack={pack.data} onExport={exportPdf} exporting={exporting} />}
          </div>
        </div>
      )}
    </div>
  );
}
