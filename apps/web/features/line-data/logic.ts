/** Pure helpers for "Connect the line's data" (brief 199). Fixed rules, no AI. Unit-tested in logic.test.ts. */
import type { BrowseResult, Connection, Health, MapItem, SignalRole } from "../connections/types";

export const READ_ONLY_LABEL = "Read-only connection";
export const READ_ONLY_TEXT = "The collector on your network only reads tags, topics or rows and sends them out over HTTPS. Nothing here writes to a PLC, MES, historian or CMMS.";

export type SlotKey = "state" | "good" | "reject" | "stop_reason";
export const SLOTS: { key: SlotKey; role: SignalRole; label: string; hint: string }[] = [
  { key: "state", role: "run_state", label: "State", hint: "Running, stopped, faulted or idle" },
  { key: "good", role: "good_count", label: "Good count", hint: "Counter of good parts" },
  { key: "reject", role: "reject_count", label: "Reject count", hint: "Counter of rejected parts" },
  { key: "stop_reason", role: "fault_code", label: "Stop reason", hint: "Current fault or stop code" },
];
export const ALARMS_NOTE = "Alarms come from the collector's OPC UA alarm settings (optional); there is nothing to pick here.";

export const PREVIEW_SECONDS = 30;
export const PREVIEW_EVERY_SECONDS = 3;
export const STALE_AFTER_SECONDS = 120;

export const slotOf = (role: string) => SLOTS.find((s) => s.role === role);

/** machine id -> slot -> chosen tag address ("" = none) */
export type Picks = Record<string, Partial<Record<SlotKey, string>>>;
/** machine id -> ideal cycle time text (seconds) */
export type IdealRates = Record<string, string>;

export interface SlotProblemInput { picks: Picks; ideal: IdealRates; machines: { id: string; name: string }[] }

/** Problems that block saving the mapping, in plain words. The API checks the same rules. */
export function mappingProblems({ picks, ideal, machines }: SlotProblemInput): string[] {
  const out: string[] = [];
  const names = new Map(machines.map((m) => [m.id, m.name]));
  const used = new Map<string, string>();
  let any = false;
  for (const [mid, slots] of Object.entries(picks)) {
    const name = names.get(mid) ?? "A machine";
    for (const s of SLOTS) {
      const addr = slots[s.key];
      if (!addr) continue;
      any = true;
      const prev = used.get(addr);
      if (prev) out.push(`${name}: ${s.label} uses a tag that ${prev} already uses. Each tag can feed one slot.`);
      else used.set(addr, `${name} ${s.label.toLowerCase()}`);
    }
    if (slots.good && !(Number(ideal[mid]) > 0)) out.push(`${name}: enter the ideal cycle time in seconds (needed for performance).`);
  }
  if (!any) out.push("Pick at least one tag.");
  return out;
}

export function picksFromMap(items: Pick<MapItem, "address" | "machine_id" | "role" | "params">[]): { picks: Picks; ideal: IdealRates } {
  const picks: Picks = {}, ideal: IdealRates = {};
  for (const it of items) {
    const s = slotOf(it.role);
    if (!s) continue;                                   // speed: kept as-is by the API, not edited here
    (picks[it.machine_id] ??= {})[s.key] = it.address;
    const r = it.params?.ideal_cycle_seconds;
    if (it.role === "good_count" && r != null) ideal[it.machine_id] = String(r);
  }
  return { picks, ideal };
}

/** Suggested picks from the API's name-based suggestions: only where nothing is picked yet. */
export function suggestPicks(browse: BrowseResult, current: Picks): Picks {
  const out: Picks = JSON.parse(JSON.stringify(current));
  for (const s of browse.suggestions) {
    const slot = slotOf(s.role);
    if (!slot || !s.machine_id) continue;
    const m = (out[s.machine_id] ??= {});
    if (!m[slot.key]) m[slot.key] = s.address;
  }
  return out;
}

export function mapBody(picks: Picks, ideal: IdealRates, keep: MapItem[] = []): { items: MapItem[] } {
  const items: MapItem[] = keep.filter((k) => !slotOf(k.role));    // roles this page does not edit (speed)
  for (const [mid, slots] of Object.entries(picks)) {
    for (const s of SLOTS) {
      const address = slots[s.key];
      if (!address) continue;
      items.push({ address, machine_id: mid, role: s.role,
        params: s.role === "good_count" ? { ideal_cycle_seconds: Number(ideal[mid]) } : {} });
    }
  }
  return { items };
}

/** Group tag names by their first path segment so a long list reads like a tree. */
export function groupTags(items: { address: string; name: string | null }[], search: string, limit = 400) {
  const q = search.trim().toLowerCase();
  const rows = items.filter((i) => !q || (i.name ?? i.address).toLowerCase().includes(q) || i.address.toLowerCase().includes(q))
    .slice(0, limit);
  const groups = new Map<string, { address: string; label: string }[]>();
  for (const i of rows) {
    const parts = (i.name ?? i.address).split("/");
    const folder = parts.length > 1 ? parts.slice(0, -1).join("/") : "Tags";
    const list = groups.get(folder) ?? [];
    list.push({ address: i.address, label: parts[parts.length - 1] });
    groups.set(folder, list);
  }
  return [...groups.entries()].map(([folder, tags]) => ({ folder, tags }));
}

// ---- the data checklist ----------------------------------------------------------------------

export type Readiness = "ready" | "needs";
export interface ChecklistItem { key: "availability" | "performance" | "quality" | "downtime_reasons"; label: string; state: Readiness; text: string }

/** What a machine's mapping gives you, by fixed rules:
 *  availability  needs State;  performance needs Good count and an ideal rate;  quality needs Good and Reject count;
 *  downtime reasons need State and Stop reason. */
export function machineChecklist(items: Pick<MapItem, "role" | "params">[]): ChecklistItem[] {
  const has = (r: SignalRole) => items.some((i) => i.role === r);
  const rate = items.some((i) => i.role === "good_count" && Number(i.params?.ideal_cycle_seconds) > 0);
  const row = (key: ChecklistItem["key"], label: string, need: string | null, ready: string): ChecklistItem =>
    ({ key, label, state: need ? "needs" : "ready", text: need ? `${label}: ${need}.` : `${label}: ${ready}.` });
  return [
    row("availability", "Availability", has("run_state") ? null : "needs a State tag", "ready"),
    row("performance", "Performance", !has("good_count") ? "needs a Good count" : !rate ? "needs ideal rate" : null, "ready"),
    row("quality", "Quality", !has("good_count") ? "needs a Good count" : !has("reject_count") ? "needs reject count" : null, "ready"),
    row("downtime_reasons", "Stop reasons", !has("run_state") ? "needs a State tag" : !has("fault_code") ? "needs a stop reason tag" : null, "ready"),
  ];
}

export interface LineChecklistRow { machine_id: string; machine_name: string; items: ChecklistItem[]; ready: number }
export interface LineChecklist { rows: LineChecklistRow[]; summary: ChecklistItem[]; allReady: boolean }

/** Per machine, then for the line: a KPI is "ready" for the line only when every machine has it. */
export function lineChecklist(machines: { id: string; name: string }[], items: MapItem[]): LineChecklist {
  const rows = machines.map((m) => {
    const list = machineChecklist(items.filter((i) => i.machine_id === m.id));
    return { machine_id: m.id, machine_name: m.name, items: list, ready: list.filter((i) => i.state === "ready").length };
  });
  const keys: ChecklistItem["key"][] = ["availability", "performance", "quality", "downtime_reasons"];
  const summary = keys.map((k) => {
    if (!rows.length) return { key: k, label: machineChecklist([]).find((i) => i.key === k)!.label, state: "needs" as Readiness, text: "Add a machine to the line first." };
    const per = rows.map((r) => ({ r, it: r.items.find((i) => i.key === k)! }));
    const bad = per.filter((p) => p.it.state === "needs");
    if (!bad.length) return { key: k, label: per[0].it.label, state: "ready" as Readiness, text: `${per[0].it.label}: ready.` };
    const first = bad[0];
    const more = bad.length > 1 ? ` (and ${bad.length - 1} more machine${bad.length > 2 ? "s" : ""})` : "";
    return { key: k, label: first.it.label, state: "needs" as Readiness, text: `${first.it.text.replace(/\.$/, "")} on ${first.r.machine_name}${more}.` };
  });
  return { rows, summary, allReady: summary.every((s) => s.state === "ready") };
}

// ---- test result, preview and health --------------------------------------------------------

/** The Test button's answer in plain words, from what the collector last reported for this connection. */
export function testResult(c: Pick<Connection, "status" | "browsed" | "last_seen">): { ok: boolean; text: string } {
  if (c.browsed > 0) return { ok: true, text: `Connected read-only. Found ${c.browsed} tag${c.browsed === 1 ? "" : "s"}.` };
  if (c.last_seen) return { ok: false, text: "Connected, but the source lists no tags. Check that the login can browse." };
  return { ok: false, text: "No answer from the collector yet. Install it with the config below, then test again." };
}

export interface PreviewSample { address: string; value: string | null; seen: string | null }
export interface PreviewRow { address: string; value: string | null; ageSeconds: number | null; state: "live" | "quiet" | "waiting" }

/** Where each picked tag stands after `now`: live when it updated within the window, quiet when it has a value
 *  that has not changed, waiting when nothing has arrived. */
export function previewRows(addresses: string[], samples: PreviewSample[], now: number): PreviewRow[] {
  const by = new Map(samples.map((s) => [s.address, s]));
  return addresses.map((a) => {
    const s = by.get(a);
    if (!s || s.value == null || !s.seen) return { address: a, value: null, ageSeconds: null, state: "waiting" as const };
    const age = Math.max(0, Math.round((now - Date.parse(s.seen)) / 1000));
    return { address: a, value: s.value, ageSeconds: age, state: age <= PREVIEW_EVERY_SECONDS * 3 ? "live" as const : "quiet" as const };
  });
}

export function previewSummary(rows: PreviewRow[]): string {
  if (!rows.length) return "Pick tags first.";
  const live = rows.filter((r) => r.state !== "waiting").length;
  return live === rows.length ? `All ${rows.length} tags gave a value.`
    : `${live} of ${rows.length} tags gave a value. ${rows.length - live} still waiting.`;
}

export interface HealthLine { tone: "danger" | "accent" | "success"; text: string }

/** Health in plain words: last value time, stale tags and gaps. Fixed thresholds. */
export function healthLines(h: Health, now = Date.now()): HealthLine[] {
  const out: HealthLine[] = [];
  if (h.status === "down") out.push({ tone: "danger", text: h.alert ?? "Connection down: no values are arriving." });
  for (const s of h.signals.filter((x) => x.stale)) {
    const ago = s.last_seen ? `, last value ${ageText(s.last_seen, now)}` : ", no value yet";
    out.push({ tone: "accent", text: `${s.machine_name ?? "A machine"} · ${s.role.replace(/_/g, " ")} stopped updating${ago}.` });
  }
  for (const g of h.gaps.slice(0, 3)) out.push({ tone: "accent", text: `Gap of ${Math.round(g.minutes)} min in ${g.address}.` });
  if (!out.length) out.push({ tone: "success", text: "Every mapped tag is updating." });
  return out;
}

export function ageText(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

// ---- sample mode: the line simulator's tags --------------------------------------------------

const SAMPLE_TAGS: { tag: string; role: SignalRole }[] = [
  { tag: "State", role: "run_state" }, { tag: "GoodCount", role: "good_count" }, { tag: "RejectCount", role: "reject_count" },
  { tag: "FaultCode", role: "fault_code" }, { tag: "Speed", role: "speed" }, { tag: "Temperature", role: "speed" },
];

/** A synthetic tag tree for the line's machines (sample mode), with name-based suggestions. */
export function sampleBrowse(machines: { id: string; name: string }[]): BrowseResult {
  const items: BrowseResult["items"] = [], suggestions: BrowseResult["suggestions"] = [];
  for (const m of machines) {
    for (const t of SAMPLE_TAGS) {
      const address = `ns=2;s=${m.name.replace(/\W+/g, "")}.${t.tag}`;
      const name = `${m.name}/${t.tag}`;
      items.push({ address, name });
      if (t.tag !== "Temperature" && t.tag !== "Speed") {
        suggestions.push({ address, name, role: t.role, machine_id: m.id, machine_name: m.name,
          why: `name has '${t.tag.toLowerCase()}'`, confirmed: false });
      }
    }
  }
  return { items, suggestions, machines };
}

/** Simulated reading `tick` seconds in: counters climb, state flips now and then. Deterministic. */
export function sampleValue(address: string, tick: number): string {
  const t = address.split(".").pop() ?? "";
  if (t === "State") return tick % 17 < 14 ? "1" : "3";
  if (t === "GoodCount") return String(18_000 + tick * 2);
  if (t === "RejectCount") return String(120 + Math.floor(tick / 9));
  if (t === "FaultCode") return tick % 17 < 14 ? "0" : "F12";
  return String(140 + (tick % 5));
}
