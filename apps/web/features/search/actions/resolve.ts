/**
 * Which actions the palette shows for what was typed, and in what order (brief 255). Pure, unit-tested.
 * - Nothing typed: the actions that fit the page you are on (the "Here" group); none elsewhere.
 * - `ticket L3 conveyor jam`: that action, with the line and title taken from the words (deterministic, see ./parse).
 * - Anything else: actions whose name, verbs or keywords match, scored like search; "here" ones first.
 */
import { scoreItem } from "../rank";
import { parseCommand, type Place } from "./parse";
import { ACTION_VERBS, actionById, hrefFor, isHere, visibleActions, type ActionAccess, type ActionArgs, type ActionContext, type ActionDef } from "./registry";

export interface ActionHit { action: ActionDef; here: boolean; href: string; label: string; sublabel?: string; shortcut?: string }

export interface Known { lines: Place[]; machines: Place[] }

function hit(action: ActionDef, ctx: ActionContext, args: ActionArgs, names: { line?: string | null; machine?: string | null }): ActionHit {
  const parts = [names.machine, names.line].filter(Boolean) as string[];
  const label = args.title && action.id !== "assign-me" ? `${action.label}: ${args.title}` : action.label;
  return { action, here: isHere(action, ctx), href: hrefFor(action, args), label, sublabel: parts.length ? parts.join(" · ") : undefined, shortcut: action.shortcut };
}

export function resolveActions(query: string, ctx: ActionContext, known: Known, access: ActionAccess): ActionHit[] {
  const visible = visibleActions(ctx, access);
  const q = query.trim();
  const base: ActionArgs = { lineId: ctx.lineId, machineId: ctx.machineId, ticketId: ctx.ticketId };
  const ctxNames = {
    line: known.lines.find((l) => l.id === ctx.lineId)?.name,
    machine: known.machines.find((m) => m.id === ctx.machineId)?.name,
  };

  if (!q) return visible.filter((a) => isHere(a, ctx)).map((a) => hit(a, ctx, base, ctxNames));

  const parsed = parseCommand(q, ACTION_VERBS, known.lines, known.machines);
  if (parsed && visible.some((a) => a.id === parsed.actionId)) {
    const action = actionById(parsed.actionId)!;
    const args: ActionArgs = {
      ...base,
      lineId: parsed.lineId ?? (parsed.machineId ? null : base.lineId),
      machineId: parsed.machineId ?? (parsed.lineId && parsed.lineId !== ctx.lineId ? null : base.machineId),
      title: parsed.title || undefined,
    };
    const names = parsed.lineId || parsed.machineId ? { line: parsed.lineName ?? known.lines.find((l) => l.id === args.lineId)?.name, machine: parsed.machineName } : ctxNames;
    return [hit(action, ctx, args, names)];
  }

  const scored = visible
    .map((a) => ({ a, score: scoreItem({ kind: "page", label: a.label, href: "", keywords: [...a.verbs, ...a.keywords] }, q) }))
    .filter((x) => x.score > 0)
    .sort((x, y) => Number(isHere(y.a, ctx)) - Number(isHere(x.a, ctx)) || y.score - x.score);
  return scored.map(({ a }) => hit(a, ctx, base, ctxNames));
}
