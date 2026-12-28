/** Approving signals in groups (brief 365): the pure parts of the screen. What may share an approval is decided by
 *  the API (rules.signal_groups); this only keeps track of what a person took out or typed. */
import type { Translate } from "../../lib/i18n/index";
import type { components } from "../../lib/api/schema";

export type SignalPlan = components["schemas"]["SignalPlanOut"];
export type SignalItem = components["schemas"]["SignalItemOut"];
export type SignalGroup = components["schemas"]["SignalGroupOut"];
export type ApproveItem = components["schemas"]["SignalApproveItemIn"];

export const itemKey = (i: { connection_id: string; address: string }) => `${i.connection_id}|${i.address}`;

/** Ideal cycle times: one typed for a group (keyed by the group), or for one signal (keyed by the signal). */
export type Cycles = Record<string, string>;

export function cycleFor(i: SignalItem, cycles: Cycles, group?: SignalGroup): number | null {
  const typed = cycles[itemKey(i)] || (group ? cycles[group.key] : "");
  const n = typed ? Number(typed.replace(",", ".")) : group?.ideal_cycle_seconds ?? NaN;
  return Number.isFinite(n) && n > 0 ? n : null;
}

/** The group as it would be approved: what was taken out is left out, and holds only count for what stays. */
export function groupNow(group: SignalGroup, out: ReadonlySet<string>, cycles: Cycles) {
  const items = group.items.filter((i) => !out.has(itemKey(i)));
  const staying = new Set(items.map((i) => i.machine_id));
  const held = group.held.filter((h) => staying.has(h.machine_id));
  const needsCycle = group.role === "good_count" && items.some((i) => cycleFor(i, cycles, group) == null);
  return { items, held, needsCycle, ready: items.length > 0 && held.length === 0 && !needsCycle };
}

export function approveBody(items: SignalItem[], cycles: Cycles, group?: SignalGroup, machine?: string) {
  return {
    group_key: group?.key ?? null,
    items: items.map((i): ApproveItem => ({
      connection_id: i.connection_id, address: i.address, machine_id: i.machine_id ?? machine ?? "",
      ideal_cycle_seconds: i.role === "good_count" ? cycleFor(i, cycles, group) : null,
    })),
  };
}

export function roleName(t: Translate, role: string): string {
  return t(`signals.role.${role}`);
}

export function groupTitle(t: Translate, group: SignalGroup, n: number): string {
  const vars = { role: roleName(t, group.role), tag: group.tag, kind: group.kind ?? "", n };
  return t(group.kind ? "signals.group.title_kind" : "signals.group.title", vars);
}

/** The rule of a group in one sentence: what approving it says about each tag. */
export function groupRule(t: Translate, group: SignalGroup): string {
  if (group.role !== "run_state") return t(`signals.rule.${group.role}`, { tag: group.tag });
  const states = group.states ?? {};
  const means = (["running", "stopped", "idle", "faulted"] as const).filter((s) => states[s]?.length)
    .map((s) => `${states[s]!.join("/")} = ${t(`signals.state.${s}`)}`).join(", ");
  return t("signals.rule.run_state", { tag: group.tag, means });
}

export function heldText(t: Translate, held: SignalGroup["held"]): string[] {
  return held.map((h) => t(`signals.held.${h.code}`, { machine: h.machine_name }));
}

export function whyText(t: Translate, item: SignalItem): string[] {
  return (item.why ?? []).map((w) => {
    const data = (w.data ?? {}) as Record<string, unknown>;
    return t(`signals.why.${w.code}`, {
      tag: String(data.tag ?? item.tag), usual: String(data.usual ?? ""), count: Number(data.count ?? 0),
      value: String(data.value ?? ""), tags: Array.isArray(data.tags) ? data.tags.join(", ") : "",
    });
  });
}

export const waitingCount = (plan: SignalPlan) =>
  plan.names.reduce((n, q) => n + q.items.length, 0) + plan.singles.length +
  plan.groups.reduce((n, g) => n + g.items.length, 0);

/** Is a value still to come? Then look again soon. */
export const valuesMissing = (plan: SignalPlan) =>
  [...plan.singles, ...plan.groups.flatMap((g) => g.items), ...plan.names.flatMap((q) => q.items)].some((i) => i.value == null);

/** Connections with something approved that are not reading it into the numbers yet. */
export const toTurnOn = (plan: SignalPlan) => plan.connections.filter((c) => c.mapped > 0 && c.status !== "on");
