"use client";
/**
 * Read-only ladder-style rendering of one rung (brief 92). Not an editor: nothing here can change logic.
 * Contacts and coils are drawn as ladder symbols, other instructions as boxes; branches as parallel legs between
 * two vertical lines. Every element shows its tag, description, I/O address, module and catalog number, and,
 * when a collector is connected, its value with age. Passing / blocking / stale is said in words, never only
 * by colour.
 */
import { Badge, CatalogNo, cx } from "@/components/ui/primitives";
import { EFFECT_LABEL, EFFECT_TONE, energizedText, ioLine, operandLabel, presetText, symbol, valueText } from "./logic";
import type { Condition, Effect, Operand, RungNode, RungTrace } from "./types";

const WIRE_Y = "top-[18px]";

function effectOf(node: RungNode, byId: Map<number, Condition>): Effect | null {
  if (node.role !== "condition" || node.id == null) return null;
  return byId.get(node.id)?.effect ?? "unknown";
}

const EFFECT_FRAME: Record<Effect, string> = {
  causing: "border-danger bg-danger-soft",
  blocking: "border-info bg-info-soft",
  stale: "border-line-strong border-dashed bg-surface-sunken",
  unknown: "border-line bg-surface",
};

function OperandLines({ op, now, compact }: { op: Operand; now: number; compact?: boolean }) {
  if (op.literal != null || op.text === "?") return <span className="font-mono text-xs text-ink-muted">{op.text}</span>;
  const io = ioLine(op);
  const value = valueText(op, now);
  const preset = presetText(op);
  return (
    <span className="flex min-w-0 flex-col gap-0.5 text-left">
      <span className="truncate font-mono text-xs font-semibold text-ink" title={op.alias_chain.length > 1 ? `Alias chain: ${op.alias_chain.join(" → ")}` : undefined}>
        {operandLabel(op)}
      </span>
      {op.description && !compact && <span className="line-clamp-2 text-[11px] leading-tight text-ink-muted">{op.description}</span>}
      {op.member_note && <span className="text-[11px] leading-tight text-ink-muted">{op.member_note}</span>}
      {io && <span className="truncate font-mono text-[11px] leading-tight text-ink-faint" title={op.module_description ?? undefined}>{io}</span>}
      {preset && <span className="text-[11px] leading-tight text-ink-muted">{preset}</span>}
      {op.system && <span className="text-[11px] leading-tight text-ink-muted">Controller status</span>}
      {value && (
        <span className={cx("font-mono text-[11px] leading-tight tabular-nums", op.freshness === "stale" ? "text-ink-faint italic" : "text-ink")}>
          {value}
        </span>
      )}
    </span>
  );
}

function Element({ node, byId, now, targetLabel }: { node: RungNode; byId: Map<number, Condition>; now: number; targetLabel: string }) {
  const sym = symbol(node.mnemonic);
  const eff = effectOf(node, byId);
  const target = node.role === "target";
  const ops = (sym ? node.operands.slice(0, 1) : node.operands).filter((o) => o.text !== "?");
  const title = eff ? `${node.mnemonic} ${node.operands[0]?.text ?? ""}: ${EFFECT_LABEL[eff]}` : node.mnemonic ?? "";
  return (
    <div className="relative flex shrink-0 items-start" role="listitem" aria-label={title}>
      <span aria-hidden className={cx("absolute left-0 right-0 h-px bg-ink-faint", WIRE_Y)} />
      <div className={cx("relative mx-2 flex w-36 flex-col gap-1 rounded-md border px-2 py-1.5",
        eff ? EFFECT_FRAME[eff] : target ? "border-accent bg-accent-soft" : "border-line bg-surface")}>
        <span className="flex items-center justify-between gap-1">
          <span className={cx("font-mono text-sm font-semibold", sym ? "tracking-widest" : "")}>
            {sym ?? <span className="rounded border border-line-strong px-1 text-xs">{node.mnemonic}</span>}
          </span>
          {sym && <span className="font-mono text-[10px] text-ink-faint">{node.mnemonic}</span>}
          {target && <span className="text-[10px] font-semibold uppercase tracking-wide text-accent-strong">{targetLabel}</span>}
        </span>
        {ops.map((o, i) => <OperandLines key={i} op={o} now={now} compact={!sym && ops.length > 2} />)}
        {eff && <span className="text-[11px] font-medium">{EFFECT_LABEL[eff]}</span>}
      </div>
    </div>
  );
}

type Ctx = { byId: Map<number, Condition>; now: number; targetLabel: string };

function Series({ nodes, byId, now, targetLabel }: { nodes: RungNode[] } & Ctx) {
  return (
    <div className="relative flex items-start" role="list">
      {nodes.length === 0 && <span aria-hidden className={cx("absolute left-0 right-0 h-px bg-ink-faint", WIRE_Y)} />}
      {nodes.map((n, i) => n.kind === "branch"
        ? <Branch key={i} node={n} byId={byId} now={now} targetLabel={targetLabel} />
        : <Element key={i} node={n} byId={byId} now={now} targetLabel={targetLabel} />)}
      <span aria-hidden className={cx("absolute right-0 h-px w-2 bg-ink-faint", WIRE_Y)} />
    </div>
  );
}

function Branch({ node, byId, now, targetLabel }: { node: RungNode } & Ctx) {
  return (
    <div className="relative mx-1 flex flex-col" role="group" aria-label={`Branch with ${node.legs.length} parallel paths`}>
      {node.legs.map((leg, i) => (
        <div key={i} className={cx("relative border-x-2 border-ink-faint px-1", i > 0 && "pt-2", i === node.legs.length - 1 && "border-b-0")}>
          <Series nodes={leg} byId={byId} now={now} targetLabel={targetLabel} />
        </div>
      ))}
    </div>
  );
}

/** One rung (RLL) or one structured-text line, with its citation, comment and evaluation. */
export function RungView({ rung, now }: { rung: RungTrace; now: number }) {
  const byId = new Map(rung.conditions.filter((c) => c.instr_id != null).map((c) => [c.instr_id as number, c]));
  const state = energizedText(rung);
  return (
    <figure className="flex flex-col gap-2" aria-label={`${rung.citation}${rung.comment ? `: ${rung.comment}` : ""}`}>
      <figcaption className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs font-semibold text-ink">{rung.citation}</span>
        {rung.instruction && <Badge>{rung.instruction}</Badge>}
        <Badge tone={rung.energized === true ? "danger" : rung.energized === false ? "info" : "neutral"}>{state}</Badge>
        {rung.feeds && <span className="text-xs text-ink-muted">drives <span className="font-mono">{rung.feeds}</span></span>}
      </figcaption>
      {rung.comment && <p className="text-xs italic text-ink-muted">“{rung.comment}”</p>}
      {rung.kind === "rung" && rung.tree.length > 0 ? (
        <div className="overflow-x-auto rounded-md border border-line bg-surface-sunken/60 py-3">
          <div className="flex min-w-max items-stretch" role="list">
            <span aria-hidden className="w-1 shrink-0 rounded-sm bg-ink-muted" />
            <Series nodes={rung.tree} byId={byId} now={now} targetLabel={rung.feeds ? "Drives" : rung.role === "resets" ? "Resets" : "Fault"} />
            <span aria-hidden className="w-1 shrink-0 rounded-sm bg-ink-muted" />
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2 rounded-md border border-line bg-surface-sunken/60 px-3 py-2">
          <code className="whitespace-pre-wrap break-all font-mono text-xs text-ink">{rung.text}</code>
          {rung.conditions.length > 0 && (
            <ul className="flex flex-wrap gap-2">
              {rung.conditions.map((c, i) => (
                <li key={i} className={cx("rounded-md border px-2 py-1", EFFECT_FRAME[c.effect])}>
                  <OperandLines op={c.operands[0]} now={now} compact />
                  <span className="text-[11px] font-medium">{c.text}: {EFFECT_LABEL[c.effect]}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {rung.note && <p className="text-xs text-ink-muted">{rung.note}</p>}
    </figure>
  );
}

/** Stacked list of the same conditions (mobile and screen readers): condition, I/O, value, verdict. */
export function ConditionList({ rows, now }: {
  rows: { citation: string; condition: Condition; operand: Operand | null }[]; now: number;
}) {
  return (
    <ul className="divide-y divide-line">
      {rows.map((r, i) => (
        <li key={i} className="flex flex-col gap-1 py-2 md:flex-row md:items-center md:gap-4">
          <span className="w-full md:w-56">
            <span className="block font-mono text-xs font-semibold">{r.condition.text}</span>
            <span className="block text-[11px] text-ink-faint">{r.citation}</span>
          </span>
          <span className="min-w-0 flex-1 text-xs text-ink-muted">
            {r.operand?.description ?? ""}
            {r.operand && ioLine(r.operand) && <span className="block font-mono text-[11px] text-ink-faint">{ioLine(r.operand)}</span>}
            {r.operand?.catalog_number && <span className="sr-only">Catalog number <CatalogNo>{r.operand.catalog_number}</CatalogNo></span>}
          </span>
          <span className="font-mono text-xs tabular-nums md:w-40">{(r.operand && valueText(r.operand, now)) ?? "—"}</span>
          <span className="md:w-36"><Badge tone={EFFECT_TONE[r.condition.effect]}>{EFFECT_LABEL[r.condition.effect]}</Badge></span>
        </li>
      ))}
    </ul>
  );
}
