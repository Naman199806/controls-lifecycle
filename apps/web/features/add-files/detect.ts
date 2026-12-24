/**
 * What a file is, by fixed rules (brief 329): its ending, then its own header row or first lines. No model.
 * Every kind names the screen that already reads it; that screen keeps its own check-and-confirm step.
 */
export type KindKey =
  | "rockwell_l5x" | "siemens_aml" | "mitsubishi_gx" | "robot_program" | "robot_alarms" | "mes_downtime"
  | "mes_production" | "asset_register" | "work_orders" | "storeroom" | "process_data" | "hmi_alarm_map"
  | "hmi_alarm_log" | "pm_tasks" | "manual" | "machine_model" | "floor_plan" | "plant_plan";

export type Scope = "none" | "plant" | "line" | "machine";
export interface Ids { plant?: string; line?: string; machine?: string }

export interface FileKind { key: KindKey; label: string; screen: string; needs: Scope; href: (i: Required<Ids>) => string }

const e = encodeURIComponent;
const machine = (tail: string) => (i: Required<Ids>) => `/machines/${e(i.machine)}${tail}`;

export const FILE_KINDS: readonly FileKind[] = [
  { key: "rockwell_l5x", label: "Rockwell PLC project (L5X)", screen: "Machine devices", needs: "machine", href: machine("/devices") },
  { key: "siemens_aml", label: "Siemens PLC project (AML)", screen: "Machine devices", needs: "machine", href: machine("/devices") },
  { key: "mitsubishi_gx", label: "Mitsubishi module list", screen: "Machine devices", needs: "machine", href: machine("/devices") },
  { key: "robot_program", label: "Robot program", screen: "Machine devices", needs: "machine", href: machine("/devices") },
  { key: "robot_alarms", label: "Robot alarm history", screen: "Machine devices", needs: "machine", href: machine("/devices") },
  { key: "mes_downtime", label: "Stop log (MES downtime)", screen: "Line KPIs", needs: "line", href: (i) => `/lines/${e(i.line)}/kpis` },
  { key: "mes_production", label: "Production counts (MES)", screen: "Line KPIs", needs: "line", href: (i) => `/lines/${e(i.line)}/kpis` },
  { key: "asset_register", label: "Asset register", screen: "Import an asset register", needs: "none", href: () => "/import/assets" },
  { key: "work_orders", label: "Work orders", screen: "Import work orders", needs: "none", href: () => "/work-orders/import" },
  { key: "storeroom", label: "Storeroom list", screen: "Installed base", needs: "none", href: () => "/installed-base" },
  { key: "process_data", label: "Process data", screen: "Machine process", needs: "machine", href: machine("/process") },
  { key: "hmi_alarm_map", label: "HMI alarm list", screen: "HMI setup", needs: "machine", href: (i) => `/hmi/setup/${e(i.machine)}` },
  { key: "hmi_alarm_log", label: "HMI alarm log", screen: "HMI setup", needs: "machine", href: (i) => `/hmi/setup/${e(i.machine)}` },
  { key: "pm_tasks", label: "PM task list", screen: "Line PM tasks", needs: "line", href: (i) => `/lines/${e(i.line)}/pm?view=tasks` },
  { key: "manual", label: "Machine manual (fault codes)", screen: "Troubleshoot", needs: "machine", href: machine("/troubleshoot") },
  { key: "machine_model", label: "Machine 3D model", screen: "Machine card", needs: "machine", href: machine("#model-3d") },
  { key: "floor_plan", label: "Floor plan of a line", screen: "Line layout editor", needs: "line", href: (i) => `/lines/${e(i.line)}/layout-editor` },
  { key: "plant_plan", label: "Floor plan of the plant", screen: "Plant map", needs: "plant", href: (i) => `/plants/${e(i.plant)}/map` },
];

export const kindOf = (key: KindKey): FileKind => FILE_KINDS.find((k) => k.key === key)!;
export const hrefFor = (key: KindKey, ids: Ids): string =>
  kindOf(key).href({ plant: ids.plant ?? "", line: ids.line ?? "", machine: ids.machine ?? "" });

/** One CSV or TSV line into cells; quotes as spreadsheets write them. */
function cells(line: string, delimiter: string): string[] {
  const out: string[] = [];
  let cur = "", quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (quoted) {
      if (c === '"' && line[i + 1] === '"') { cur += '"'; i++; } else if (c === '"') quoted = false; else cur += c;
    } else if (c === '"') quoted = true;
    else if (c === delimiter) { out.push(cur); cur = ""; } else cur += c;
  }
  out.push(cur);
  return out.map((v) => v.trim());
}

function table(text: string): string[][] {
  const lines = text.replace(/^﻿/, "").split(/\r?\n/);
  const first = lines.find((l) => l.trim()) ?? "";
  const delimiter = [";", "\t"].find((d) => first.split(d).length > first.split(",").length) ?? ",";
  return lines.filter((l) => l.trim()).map((l) => cells(l, delimiter));
}

const lower = (row: string[]) => row.map((c) => c.toLowerCase());

/** The header row's telling columns, in the order they are tried. */
const CSV_RULES: [KindKey, string[]][] = [
  ["work_orders", ["wonum", "assetnum"]],
  ["asset_register", ["assetnum", "description"]],
  ["mitsubishi_gx", ["module type", "model name"]],
  ["mes_downtime", ["start time", "end time", "reason"]],
  ["mes_production", ["shift", "good", "scrap"]],
  ["hmi_alarm_map", ["trigger tag", "trigger bit"]],
  ["hmi_alarm_log", ["msg number", "transition"]],
  ["robot_alarms", ["date/time", "code", "severity", "message"]],
  ["pm_tasks", ["title", "interval_days"]],
  ["storeroom", ["part number", "on hand"]],
  // Other exporters' spellings of an asset register.
  ["asset_register", ["equipment", "description", "functional location"]],
];

const BY_ENDING: Record<string, [KindKey, string]> = {
  l5x: ["rockwell_l5x", "it ends in .L5X"], aml: ["siemens_aml", "it ends in .aml"],
  ls: ["robot_program", "it is a FANUC TP program (.ls)"], dg: ["robot_program", "it is a FANUC diagnostic file (.dg)"],
  mod: ["robot_program", "it is an ABB RAPID module (.mod)"], modx: ["robot_program", "it is an ABB RAPID module"],
  sys: ["robot_program", "it is an ABB system module (.sys)"], pdf: ["manual", "it is a PDF, read for fault codes"],
  step: ["machine_model", "it is a STEP 3D model"], stp: ["machine_model", "it is a STEP 3D model"],
  iges: ["machine_model", "it is an IGES 3D model"], igs: ["machine_model", "it is an IGES 3D model"],
};

/** `text`: the start of the file (the whole of a drawing). Null when the rules cannot tell. */
export function detectKind(name: string, text: string): { kind: KindKey; why: string } | null {
  const ending = name.toLowerCase().split(".").pop() ?? "";
  if (ending in BY_ENDING) return { kind: BY_ENDING[ending][0], why: BY_ENDING[ending][1] };
  if (ending === "dxf") {
    // A plant drawing keeps one outline per line on a lines layer; a line's drawing keeps machines.
    const layers = new Set([...text.matchAll(/^\s*8\r?\n\s*(\S[^\r\n]*)/gm)].map((m) => m[1].trim().toUpperCase()));
    const lines = [...layers].some((l) => /^LINES?$/.test(l)) && ![...layers].some((l) => l.startsWith("MACH"));
    return lines ? { kind: "plant_plan", why: "the drawing has a layer of line outlines" }
      : { kind: "floor_plan", why: "the drawing is one area with machines" };
  }
  if (ending !== "csv" && ending !== "txt") return null;
  const rows = table(text).slice(0, 12);
  for (const [kind, want] of CSV_RULES) {
    if (rows.some((r) => { const have = lower(r); return want.every((w) => have.includes(w)); }))
      return { kind, why: `its columns include ${want.join(", ")}` };
  }
  const [head, first] = rows;
  if (head && first && /^(timestamp|time|date ?time)$/i.test(head[0]) && head.length > 1
      && first.slice(1).every((v) => v !== "" && Number.isFinite(Number(v))))
    return { kind: "process_data", why: "a time column followed by numbers only" };
  return null;
}

const NAME_COLUMNS: Partial<Record<KindKey, { lines?: string; machines?: string }>> = {
  mes_downtime: { lines: "line", machines: "machine" },
  mes_production: { lines: "line", machines: "machine" },
  pm_tasks: { machines: "machine" },
};

/** The distinct line and machine names a file uses, for the kinds that are saved without a preview of their own. */
export function namesIn(kind: KindKey, text: string): { lines: string[]; machines: string[] } {
  const want = NAME_COLUMNS[kind];
  const rows = want ? table(text) : [];
  const head = rows.length ? lower(rows[0]) : [];
  const column = (name?: string) => {
    const i = name ? head.indexOf(name) : -1;
    return i < 0 ? [] : [...new Set(rows.slice(1).map((r) => r[i] ?? "").filter(Boolean))].slice(0, 100);
  };
  return { lines: column(want?.lines), machines: column(want?.machines) };
}

const words = (s: string) => (s.replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase().match(/[a-z]{4,}/g) ?? []);

/** The one machine (or line) the file's name points at, or null: "PALLET_L3.LS" is the Palletizer robot's. */
export function suggestByName(fileName: string, things: readonly { id: string; name: string }[]): string | null {
  const have = words(fileName.replace(/\.[^.]+$/, ""));
  const scored = things.map((t) => ({ id: t.id, n: have.filter((w) => words(t.name).some((x) => x.startsWith(w))).length }))
    .sort((a, b) => b.n - a.n);
  return scored[0]?.n && scored[0].n > (scored[1]?.n ?? 0) ? scored[0].id : null;
}
