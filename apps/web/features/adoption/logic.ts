/** Display helpers for the adoption page (brief 148). The numbers and nudges come from the server's fixed rules
 *  (rules.adoption); nothing here decides anything. */
import type { AdoptionGroup, AdoptionNudge, AdoptionRole, LineAdoption } from "./types";

export const ROLE_LABEL: Record<string, string> = {
  owner: "Line owners", engineer: "Engineers", maintenance: "Maintenance", operator: "Operators",
  viewer: "Viewers", contractor: "Contractors", other: "Not on the line list",
};

export function pct(x: number | null | undefined): string {
  return x == null ? "—" : `${Math.round(x * 100)}%`;
}

export function minutes(x: number | null | undefined): string {
  if (x == null) return "—";
  return x < 1 ? "under 1 min" : `${Number.isInteger(x) ? x : x.toFixed(1)} min`;
}

export function barWidth(share: number | null | undefined): number {
  if (share == null || !Number.isFinite(share)) return 0;
  return Math.max(0, Math.min(100, Math.round(share * 100)));
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function groupLine(g: AdoptionGroup): string {
  if (!g.stops) return g.uses ? `No stops · ${plural(g.uses, "use")}` : "No stops";
  const base = `${g.handled} of ${plural(g.stops, "stop")} handled`;
  return g.median_minutes == null ? base : `${base} · median ${minutes(g.median_minutes)} to first use`;
}

export function roleLine(r: AdoptionRole): string {
  if (!r.members) return `${plural(r.uses, "use")}`;
  return `${r.active} of ${r.members} used it · ${plural(r.uses, "use")}`;
}

export function dayLabel(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  return d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
}

export function whenLabel(iso: string | null): string {
  if (!iso) return "Not yet";
  const d = new Date(iso);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/** Where each "what to try" goes. Keys come from rules.adoption.TRY_LABELS. */
export function tryHref(key: string, lineId: string): string | null {
  switch (key) {
    case "show_qr": return `/floor/labels?line=${encodeURIComponent(lineId)}`;
    case "add_chat_channel":
    case "check_chat_channel": return "/embed/setup";
    case "walkthrough": return "/use-cases";
    case "check_channel": return "/settings/integrations";
    default: return null;
  }
}

export function refsLine(n: AdoptionNudge): string {
  const stops = n.refs.filter((r) => r.startsWith("downtime:")).length;
  if (stops) return `Points to ${plural(stops, "stop")} in the plant's stop log`;
  if (n.rule === "channel_failing") return `Points to ${plural(n.refs.length, "failed try", "failed tries")}`;
  return "";
}

export function activePeople(a: LineAdoption): { active: number; members: number } {
  const onList = a.by_role.filter((r) => r.role !== "other");
  return { active: onList.reduce((s, r) => s + r.active, 0), members: onList.reduce((s, r) => s + r.members, 0) };
}

export function failingChannels(a: LineAdoption): number {
  return a.nudges.filter((n) => n.rule === "channel_failing").length;
}

/** Team nudges first (they are for everyone), then the coaching ones; the server's order within each. */
export function orderedNudges(nudges: AdoptionNudge[]): AdoptionNudge[] {
  return [...nudges.filter((n) => n.audience === "team"), ...nudges.filter((n) => n.audience === "coach")];
}
