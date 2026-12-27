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
  { kind: "plc", label: "PLC (direct)", hint: "Rockwell, Siemens, Modbus TCP or Mitsubishi, read by its own protocol.", example: "Filler PLC" },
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

export const WAITING_LABEL = "Waiting for its password on the plant PC";

/** The badge for a connection: the plant PC not having what it needs comes before the web's own status. */
export function statusBadge(c: Pick<Connection, "status" | "health">) {
  return c.health.collector === "waiting" ? { label: WAITING_LABEL, tone: "accent" as const } : STATUS_TEXT[c.status];
}

/** What to type, in an administrator PowerShell on the plant PC (brief 334). */
export function setupCommand(id: string): string {
  return `& "$env:ProgramFiles\\ControlsLifecycle\\Collector\\collector.exe" connection set ${id}`;
}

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

// ---- Brief 275: browse, bulk-map by name pattern, plain-words stale reasons, diagnostic bundle ----

export interface PatternRule { pattern: string; role: SignalRole }
export const MAX_PATTERN = 200;

export interface GlobMatcher { test(text: string): boolean }

/** A glob over the signal's path: `*` stays inside one folder, `**` crosses folders, `?` is one character; case-insensitive.
 *  Matched with a table, not a regex: every other character is literal and the work is bounded by pattern x text length,
 *  so no pattern can hang the page. null = unusable. */
export function compileGlob(pattern: string): GlobMatcher | null {
  const p = pattern.trim().toLowerCase();
  if (!p || p.length > MAX_PATTERN) return null;
  const tok: string[] = [];                       // "**", "*", "?", or one literal character
  for (let i = 0; i < p.length; i++) {
    if (p.startsWith("**", i)) { tok.push("**"); i++; } else tok.push(p[i]);
  }
  return {
    test(text: string): boolean {
      const t = text.slice(0, 500).toLowerCase();
      let prev = new Array<boolean>(t.length + 1).fill(false);
      prev[0] = true;
      for (const k of tok) {
        const cur = new Array<boolean>(t.length + 1).fill(false);
        if (k === "**" || k === "*") {
          cur[0] = prev[0];
          for (let j = 1; j <= t.length; j++) cur[j] = prev[j] || (cur[j - 1] && (k === "**" || t[j - 1] !== "/"));
        } else {
          for (let j = 1; j <= t.length; j++) cur[j] = prev[j - 1] && (k === "?" ? t[j - 1] !== "/" : t[j - 1] === k);
        }
        prev = cur;
      }
      return prev[t.length];
    },
  };
}

/** Rows whose name or address matches a search box (every word must appear). */
export function filterRows(rows: MapRow[], q: string): MapRow[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return rows;
  return rows.filter((r) => { const hay = `${r.name} ${r.address}`.toLowerCase(); return words.every((w) => hay.includes(w)); });
}

export interface BulkResult { rows: MapRow[]; matched: number; problems: string[] }

/** The machine for a signal named "Line1/Filler/State": the folder holding it, matched to a machine by name; else the fallback. */
function machineFor(name: string, machines: { id: string; name: string }[], fallback: string): string {
  const parts = name.split("/");
  const folder = (parts.length > 1 ? parts[parts.length - 2] : "").toLowerCase();
  if (folder) {
    const hit = machines.find((m) => { const n = m.name.toLowerCase(); return n === folder || n.includes(folder) || folder.includes(n); });
    if (hit) return hit.id;
  }
  return fallback;
}

/** Apply name-pattern rules to the browsed rows. First matching rule wins per row; a machine gets each role once.
 *  Mapped rows come back ticked (the person wrote the pattern and saw the count); nothing is saved until they save. */
export function applyPatterns(rows: MapRow[], rules: PatternRule[], machines: { id: string; name: string }[], fallbackMachineId: string): BulkResult {
  const compiled = rules.map((r) => ({ r, rx: compileGlob(r.pattern) }));
  const problems: string[] = compiled.filter((c) => !c.rx).map((c) => `"${c.r.pattern.slice(0, 40)}" is not a usable pattern (1 to ${MAX_PATTERN} characters).`);
  const taken = new Map<string, string>();
  for (const r of rows) if (r.confirmed && r.machine_id && r.role) taken.set(`${r.machine_id}|${r.role}`, r.name);
  let matched = 0;
  const next = rows.map((row) => {
    const hit = compiled.find((c) => c.rx && c.rx.test(row.name));
    if (!hit) return row;
    const machine_id = machineFor(row.name, machines, fallbackMachineId);
    if (!machine_id) { problems.push(`${row.name}: no machine to give it to. Pick a machine first.`); return row; }
    const key = `${machine_id}|${hit.r.role}`;
    const holder = taken.get(key);
    if (holder && holder !== row.name) { problems.push(`${row.name}: ${machines.find((m) => m.id === machine_id)?.name ?? "that machine"} already has ${roleLabel(hit.r.role).toLowerCase()} from ${holder}. Narrow the pattern.`); return row; }
    taken.set(key, row.name);
    matched++;
    return { ...row, machine_id, role: hit.r.role, confirmed: true, suggested: false, why: `Pattern ${hit.r.pattern}` };
  });
  return { rows: next, matched, problems };
}

export interface StaleReason { code: string; text: string; fix: string }
const SKEW_WARN_S = 30;

function spanText(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 90) return `${s} seconds`;
  if (s < 5400) return `${Math.round(s / 60)} minutes`;
  if (s < 172800) return `${Math.round(s / 3600)} hours`;
  return `${Math.round(s / 86400)} days`;
}

/** Why a stale signal is stale, in plain words, most basic cause first. null when the signal is not stale.
 *  Deterministic and mirrors integrations.plantkit.health.stale_reason; no AI. */
export function staleReason(sig: Health["signals"][number], h: Health, now = Date.now()): StaleReason | null {
  if (!sig.stale) return null;
  const connAge = h.last_seen ? now - Date.parse(h.last_seen) : null;
  if (!h.collector || connAge == null || connAge > 5 * 60_000) {
    return { code: "collector_silent", text: `The collector has not reported${connAge == null ? " yet" : ` for ${spanText(connAge)}`}.`,
      fix: "Check the collector service on its PC, and that it can reach the upload address." };
  }
  if (h.status === "down") {
    return { code: "server_unreachable", text: "The collector cannot reach the plant server.", fix: "Check the server is running and the firewall still allows the connection." };
  }
  const st = sig.status ?? "";
  if (/nodeid(unknown|invalid)|browsenameinvalid/i.test(st)) return { code: "tag_missing", text: "The server says this tag does not exist: it was probably renamed or removed.", fix: "Browse the server again and pick the tag under its new name." };
  if (/UserAccessDenied|NotReadable|AccessLevel/.test(st)) return { code: "no_access", text: "The read-only account is not allowed to read this tag.", fix: "Ask the controls engineer to give the account read access to this tag." };
  if (st.startsWith("Bad") || st.includes("Uncertain")) return { code: "bad_quality", text: `The PLC marks this value as unusable (${st}). Nothing is stored while it does.`, fix: "Check the device behind the tag (sensor, module, or the PLC program restarting)." };
  const drift = h.clock_drift_seconds;
  if (drift != null && Math.abs(drift) > SKEW_WARN_S) {
    return { code: "clock_skew", text: `The server's clock is ${spanText(Math.abs(drift) * 1000)} ${drift > 0 ? "ahead of" : "behind"} ours, so its timestamps look old or in the future.`, fix: "Fix the PLC or server clock (NTP). Stored times shift by exactly that much until then." };
  }
  if (!sig.last_seen) return { code: "never_seen", text: "No value has arrived for this tag yet.", fix: "Check the tag is in the signal map and that the collector's test passed." };
  if ((h.buffered ?? 0) > 0) return { code: "uploading_backlog", text: `${h.buffered} readings are waiting to upload; the newest are on their way.`, fix: "Nothing to do unless this does not clear: check the collector's route to the API." };
  return { code: "no_change", text: `No new value for ${spanText(now - Date.parse(sig.last_seen))}.`, fix: "Normal for a tag that only changes when the machine does. Otherwise check the PLC program is running." };
}

const SECRET_KEY = /(pass(word|wd)?|pwd|secret|token|api[_-]?key|private[_-]?key|credential|authorization|cookie|bearer|passphrase)/i;
const SECRET_TEXT: RegExp[] = [
  /-----BEGIN [A-Z ]+-----[\s\S]*?(-----END [A-Z ]+-----|$)/g,
  /\bbearer\s+[A-Za-z0-9._~+/=-]{8,}/gi,
  /\b(password|passwd|pwd|secret|token|api[_-]?key)\s*[=:]\s*\S+/gi,
  /(?<=:\/\/)[^/\s:@]+:[^/\s@]+(?=@)/g,
  /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b/g,
  /\b[A-Za-z0-9+/]{60,}={0,2}\b/g,
];
export const REMOVED = "[removed]";

export function redactText(s: string): string {
  return SECRET_TEXT.reduce((acc, rx) => acc.replace(rx, REMOVED), s);
}
export function redactDeep(v: unknown): unknown {
  if (typeof v === "string") return redactText(v);
  if (Array.isArray(v)) return v.map(redactDeep);
  if (v && typeof v === "object") {
    return Object.fromEntries(Object.entries(v as Record<string, unknown>).map(([k, x]) =>
      [k, SECRET_KEY.test(k) && x !== null && x !== "" && x !== false ? REMOVED : redactDeep(x)]));
  }
  return v;
}

/** What the plant can send us: connection, per-signal last value and age with the stale reason, recent events. No secrets. */
export function diagnosticBundle(c: Connection, h: Health, events: { kind: string; detail: Record<string, unknown>; at: string }[], now = Date.now()) {
  return redactDeep({
    generated_at: new Date(now).toISOString(),
    note: "Made on the connection page. Passwords, keys and tokens are removed. Nothing was written to your plant.",
    connection: { id: c.id, kind: c.kind, endpoint_label: c.endpoint_label, status: c.status, line: c.line_name, mapped: c.mapped, browsed: c.browsed,
      last_seen: c.last_seen, collector_config: c.collector_config },
    health: { status: h.status, collector: h.collector, last_seen: h.last_seen, clock_drift_seconds: h.clock_drift_seconds, buffered: h.buffered,
      warnings: h.warnings, alert: h.alert, gaps: h.gaps },
    signals: h.signals.map((s) => ({ address: s.address, role: s.role, machine: s.machine_name, last_value: s.last_value, last_seen: s.last_seen,
      age: agoText(s.last_seen, now), stale: s.stale, status: s.status ?? null, reason: staleReason(s, h, now)?.text ?? null })),
    events: events.slice(0, 100),
  }) as Record<string, unknown>;
}

export function diagnosticFilename(c: Pick<Connection, "id">, now = Date.now()): string {
  return `connection-${c.id.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 24)}-${new Date(now).toISOString().slice(0, 16).replace(/[-:T]/g, "")}.json`;
}

/** The nodes waiting to announce themselves again: named ones, [] when a tested MQTT connection has heard nothing at all
 *  (a quiet Sparkplug node looks exactly like that), null when there is nothing to say. */
export function waitingNodes(c: Pick<Connection, "kind" | "health" | "browsed" | "status">): string[] | null {
  if (c.kind !== "mqtt") return null;
  const named = Array.isArray(c.health.waiting_nodes) ? (c.health.waiting_nodes as string[]) : [];
  if (named.length) return named;
  return c.status !== "draft" && c.browsed === 0 ? [] : null;
}
