/** Pure helpers for the live connection wizard (brief 113). Unit-tested in logic.test.ts. */
import type { BrowseResult, Connection, ConnectionKind, ConnectionStatus, Health, MapItem, SignalRole } from "./types";

export const KINDS: { kind: ConnectionKind; label: string; hint: string; example: string }[] = [
  { kind: "opcua", label: "OPC UA", hint: "A PLC, KepServerEX or Ignition OPC UA server.", example: "Line 1 KepServer" },
  { kind: "mqtt", label: "MQTT / Sparkplug B", hint: "A broker your edge gateways publish to.", example: "Plant broker (HiveMQ)" },
  { kind: "pi", label: "PI Web API", hint: "AVEVA / OSIsoft PI historian.", example: "Site PI server" },
  { kind: "canary", label: "Canary historian", hint: "Canary read API with a read-only token.", example: "Canary on HIST01" },
  { kind: "mes_rest", label: "MES over REST", hint: "Ignition, FactoryTalk or another MES export.", example: "Ignition MES export" },
  { kind: "mes_sql", label: "MES SQL view", hint: "A reporting view the MES team publishes.", example: "FT ProductionCentre view" },
  { kind: "sql", label: "Read-only SQL", hint: "Any database with a read-only login.", example: "Line status database" },
];

export const ROLES: { role: SignalRole; label: string; hint: string }[] = [
  { role: "run_state", label: "Run state", hint: "Running, stopped, faulted or idle" },
  { role: "good_count", label: "Good count", hint: "Counter of good parts" },
  { role: "reject_count", label: "Reject count", hint: "Counter of rejected parts" },
  { role: "fault_code", label: "Fault code", hint: "Current fault or stop reason" },
  { role: "speed", label: "Speed", hint: "Shown for information" },
];

export const STEPS = ["Source", "Install and test", "Map signals", "Preview", "Turn on"] as const;

const STEP_OF: Record<ConnectionStatus, number> = { draft: 1, tested: 2, mapped: 3, on: 4, off: 4 };

/** The wizard step to open for a connection (0-based index into STEPS). */
export function currentStep(c: Pick<Connection, "status">): number {
  return STEP_OF[c.status] ?? 0;
}

export function kindLabel(kind: string): string {
  return KINDS.find((k) => k.kind === kind)?.label ?? kind;
}

export function roleLabel(role: string): string {
  return ROLES.find((r) => r.role === role)?.label ?? role;
}

export const STATUS_TEXT: Record<ConnectionStatus, { label: string; tone: "neutral" | "info" | "success" | "accent" }> = {
  draft: { label: "Not tested", tone: "neutral" },
  tested: { label: "Tested, not mapped", tone: "info" },
  mapped: { label: "Mapped, off", tone: "info" },
  on: { label: "On", tone: "success" },
  off: { label: "Off", tone: "neutral" },
};

/** A secret-looking endpoint label is refused by the API too; say it before the request. */
export function labelProblem(label: string): string | null {
  const t = label.trim();
  if (!t) return "Give the endpoint a name people recognise.";
  if (t.length > 200) return "Keep the name under 200 characters.";
  if (/:\/\/[^/\s@]*:[^/\s@]*@|(pass(word|wd)?|pwd|secret|token|api[_-]?key)\s*[=:]/i.test(t)) {
    return "This looks like it holds a password or token. Keep secrets in the collector's local config.";
  }
  return null;
}

export interface MapRow {
  address: string;
  name: string;
  machine_id: string;       // "" = not mapped
  role: SignalRole | "";
  ideal_cycle_seconds: string;
  confirmed: boolean;
  suggested: boolean;
  why: string | null;
}

/** One row per browsed address: the saved map wins, then a suggestion (unconfirmed), else empty. */
export function draftRows(browse: BrowseResult, saved: MapItem[]): MapRow[] {
  const bySaved = new Map(saved.map((m) => [m.address, m]));
  const bySug = new Map(browse.suggestions.map((s) => [s.address, s]));
  return browse.items.map((it): MapRow => {
    const m = bySaved.get(it.address);
    if (m) {
      const ideal = m.params?.ideal_cycle_seconds;
      return { address: it.address, name: it.name ?? it.address, machine_id: m.machine_id, role: m.role,
        ideal_cycle_seconds: ideal != null ? String(ideal) : "", confirmed: true, suggested: false, why: null };
    }
    const s = bySug.get(it.address);
    return { address: it.address, name: it.name ?? it.address, machine_id: s?.machine_id ?? "", role: s?.role ?? "",
      ideal_cycle_seconds: "", confirmed: false, suggested: !!s, why: s?.why ?? null };
  }).sort((a, b) => Number(b.suggested || b.confirmed) - Number(a.suggested || a.confirmed) || a.name.localeCompare(b.name));
}

/** Problems that block saving the map, in plain words (the API checks the same rules). */
export function mapProblems(rows: MapRow[]): string[] {
  const used = rows.filter((r) => r.confirmed);
  const out: string[] = [];
  if (!used.length) out.push("Confirm at least one signal.");
  const seen = new Set<string>();
  for (const r of used) {
    if (!r.machine_id || !r.role) { out.push(`${r.name}: pick a machine and a role, or untick it.`); continue; }
    const key = `${r.machine_id}|${r.role}`;
    if (seen.has(key)) out.push(`${r.name}: this machine already has a ${roleLabel(r.role).toLowerCase()} signal.`);
    seen.add(key);
    if (r.role === "good_count") {
      const v = Number(r.ideal_cycle_seconds);
      if (!(v > 0)) out.push(`${r.name}: enter the machine's ideal cycle time in seconds (needed for performance).`);
    }
  }
  return out;
}

export function mapBody(rows: MapRow[]): { items: MapItem[] } {
  return {
    items: rows.filter((r) => r.confirmed && r.machine_id && r.role).map((r) => ({
      address: r.address, machine_id: r.machine_id, role: r.role as SignalRole,
      params: r.role === "good_count" ? { ideal_cycle_seconds: Number(r.ideal_cycle_seconds) } : {},
    })),
  };
}

export function formatPct(x: number | null | undefined, digits = 1): string {
  return x == null ? "n/a" : `${(x * 100).toFixed(digits)}%`;
}

export function formatMinutes(m: number | null | undefined): string {
  if (m == null) return "n/a";
  if (m < 1) return `${Math.round(m * 60)} s`;
  if (m < 120) return `${Math.round(m * 10) / 10} min`;
  return `${Math.round((m / 60) * 10) / 10} h`;
}

export const HEALTH_TEXT: Record<Health["status"], { label: string; tone: "success" | "accent" | "danger" }> = {
  ok: { label: "Healthy", tone: "success" },
  degraded: { label: "Needs a look", tone: "accent" },
  down: { label: "Connection down", tone: "danger" },
};

/** "12 s ago", "5 min ago", "3 h ago", or "never". */
export function agoText(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export const STATE_TEXT: Record<string, { label: string; glyph: string; bar: string }> = {
  running: { label: "Running", glyph: "▶", bar: "bg-success" },
  stopped: { label: "Stopped", glyph: "■", bar: "bg-ink-faint" },
  faulted: { label: "Faulted", glyph: "!", bar: "bg-danger" },
  idle: { label: "Idle", glyph: "…", bar: "bg-status-mature" },
};

/** Timeline segments as percentages of the preview window, per machine. */
export function timeline(events: { machine_id: string; start: string; end: string; state: string }[], start: string, end: string) {
  const a = Date.parse(start), b = Date.parse(end), span = Math.max(1, b - a);
  const out = new Map<string, { left: number; width: number; state: string }[]>();
  for (const e of events) {
    const s = Math.max(a, Date.parse(e.start)), f = Math.min(b, Date.parse(e.end));
    if (f <= s) continue;
    const list = out.get(e.machine_id) ?? [];
    list.push({ left: ((s - a) / span) * 100, width: ((f - s) / span) * 100, state: e.state });
    out.set(e.machine_id, list);
  }
  return out;
}
