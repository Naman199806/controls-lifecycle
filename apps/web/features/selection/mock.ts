/**
 * Offline stand-in for the selection API (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only:
 * a subset of data/selection/parts.yml and a demo plant. The real matcher is rules.selection
 * (selection-1.0.0); this mirrors its hard filters and soft points so the screen looks like the real
 * output. `?mock=error|loading` on /select shows the other states.
 */
import { ApiError } from "../../lib/api/client";
import { derivedResponseMs } from "./logic";
import type {
  Excluded, FieldProposal, PartResult, Requirement, RequirementProposal, SelectionOptions, SelectionPlant, SelectionResult, SpecCheck,
} from "./types";

export type MockScenario = "data" | "error" | "loading";

export function scenarioFrom(value: string | null | undefined): MockScenario {
  return value === "error" || value === "loading" ? value : "data";
}

const POLICY = "selection-1.0.0";
const CATALOG = "selection-parts-0.1.0-synthetic";
export const DEMO_TEXT = "Detect clear PET bottle, 2 m/s, 50 mm gap, washdown, 24 VDC PNP, M12";

export const MOCK_PLANTS: SelectionPlant[] = [
  { id: "plant-bottling", name: "Bottling plant" },
  { id: "plant-akron", name: "Akron Assembly" },
];

export const MOCK_OPTIONS: SelectionOptions = {
  policy_version: POLICY, catalog_version: CATALOG, synthetic_catalog: true, part_count: 41,
  fields: ["sensing", "clear_objects", "sensing_range_mm", "object_speed_m_s", "object_gap_mm", "max_response_ms", "output",
    "supply_type", "supply_v", "connector", "ip_rating", "washdown", "ambient_min_c", "ambient_max_c", "mounting"],
  sensing: ["photoelectric", "inductive", "capacitive", "ultrasonic", "laser_distance", "diffuse", "background_suppression",
    "retroreflective", "retroreflective_clear", "through_beam", "inductive", "capacitive", "ultrasonic", "time_of_flight"]
    .filter((v, i, a) => a.indexOf(v) === i),
  outputs: ["pnp", "npn", "push_pull", "io_link", "analog_current", "analog_voltage", "relay"],
  connectors: ["m8", "m12", "m8_3", "m8_4", "m12_4", "m12_5", "cable"],
  ip_ratings: ["IP65", "IP66", "IP67", "IP68", "IP69K"],
  mountings: ["m8_barrel", "m12_barrel", "m18_barrel", "m30_barrel", "rectangular_small", "rectangular_medium"],
  supply_types: ["DC", "AC"],
};

interface Spec {
  cat: string; mfr: string; desc: string; category: string; principle: string; clear?: boolean; range: [number, number];
  resp: number; outputs: string[]; supply: "DC" | "AC" | "AC/DC"; volts: [number, number]; conn: string; ip: string[];
  housing: string; wash?: boolean; temp: [number, number]; mount: string; lc: string; lead: number | null;
}

const S = (cat: string, mfr: string) => `https://datasheets.example/${mfr.toLowerCase().split(" ")[0].replace("+", "-")}/${cat}.pdf`;

const PARTS: Spec[] = [
  { cat: "SYN-WLG16-C69", mfr: "SICK AG", desc: "Clear-object retroreflective sensor, stainless, washdown", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 4000], resp: 0.5, outputs: ["pnp", "io_link"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-20, 60], mount: "rectangular_small", lc: "Active", lead: 10 },
  { cat: "SYN-PZ-CLRW", mfr: "Keyence Corporation", desc: "Clear-object retroreflective sensor, washdown housing", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 2500], resp: 1, outputs: ["pnp", "npn"], supply: "DC", volts: [12, 24], conn: "m12_4", ip: ["IP67", "IP69K"], housing: "PPSU, ECOLAB tested", wash: true, temp: [-10, 55], mount: "rectangular_small", lc: "Active", lead: 3 },
  { cat: "SYN-O5G-CLR", mfr: "ifm electronic", desc: "Clear-object retroreflective sensor, stainless, IO-Link", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 3000], resp: 2, outputs: ["pnp", "io_link"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP68", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-25, 60], mount: "rectangular_small", lc: "Active Mature", lead: 21 },
  { cat: "SYN-QS18-CLR69", mfr: "Banner Engineering", desc: "Clear-object retroreflective sensor, 18 mm barrel, washdown", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 2000], resp: 0.8, outputs: ["pnp", "npn"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-20, 55], mount: "m18_barrel", lc: "End of life", lead: 35 },
  { cat: "SYN-GLV18-CLR", mfr: "Pepperl+Fuchs", desc: "Clear-object retroreflective sensor, plastic housing", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 3500], resp: 0.5, outputs: ["pnp", "io_link"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67"], housing: "ABS", temp: [-20, 55], mount: "rectangular_small", lc: "Active", lead: 7 },
  { cat: "SYN-E3Z-CLR", mfr: "Omron", desc: "Clear-object retroreflective sensor, NPN", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 2000], resp: 1, outputs: ["npn"], supply: "DC", volts: [12, 24], conn: "m8_4", ip: ["IP67", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-25, 55], mount: "rectangular_small", lc: "Active", lead: 5 },
  { cat: "SYN-WL9-CLR", mfr: "SICK AG", desc: "Clear-object retroreflective sensor, miniature (old series)", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 1500], resp: 0.5, outputs: ["pnp"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-20, 55], mount: "rectangular_small", lc: "Discontinued", lead: null },
  { cat: "SYN-BOS-CLR-M18", mfr: "Balluff", desc: "Clear-object retroreflective sensor, 18 mm barrel", category: "photoelectric", principle: "retroreflective_clear", clear: true, range: [0, 1800], resp: 25, outputs: ["pnp"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-10, 55], mount: "m18_barrel", lc: "Active", lead: 14 },
  { cat: "SYN-UM18-69", mfr: "SICK AG", desc: "Ultrasonic sensor M18, stainless, washdown", category: "ultrasonic", principle: "ultrasonic", clear: true, range: [30, 350], resp: 50, outputs: ["pnp", "io_link"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-25, 70], mount: "m18_barrel", lc: "Active", lead: 12 },
  { cat: "SYN-U-GAGE-T18", mfr: "Banner Engineering", desc: "Ultrasonic sensor 18 mm, PNP", category: "ultrasonic", principle: "ultrasonic", clear: true, range: [40, 300], resp: 8, outputs: ["pnp"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-20, 60], mount: "m18_barrel", lc: "Active", lead: 18 },
  { cat: "SYN-WL12-RR", mfr: "SICK AG", desc: "Polarized retroreflective sensor", category: "photoelectric", principle: "retroreflective", range: [0, 7000], resp: 0.5, outputs: ["pnp", "io_link"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP66", "IP67", "IP69K"], housing: "ABS/PMMA", temp: [-40, 60], mount: "rectangular_medium", lc: "Active", lead: 5 },
  { cat: "SYN-Q4X-DIF", mfr: "Banner Engineering", desc: "Rugged diffuse laser sensor, stainless", category: "photoelectric", principle: "diffuse", range: [25, 610], resp: 1, outputs: ["pnp", "npn", "io_link", "analog_current"], supply: "DC", volts: [12, 30], conn: "m12_4", ip: ["IP67", "IP68", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-10, 50], mount: "rectangular_small", lc: "Active", lead: 12 },
  { cat: "SYN-IME18-08P", mfr: "SICK AG", desc: "Inductive sensor M18, flush, 8 mm", category: "inductive", principle: "inductive", range: [0, 8], resp: 1, outputs: ["pnp"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67"], housing: "Nickel-plated brass", temp: [-25, 75], mount: "m18_barrel", lc: "Active", lead: 3 },
  { cat: "SYN-IGS-M18-SS", mfr: "ifm electronic", desc: "Inductive sensor M18, stainless, washdown", category: "inductive", principle: "inductive", range: [0, 8], resp: 1, outputs: ["pnp", "io_link"], supply: "DC", volts: [10, 36], conn: "m12_4", ip: ["IP68", "IP69K"], housing: "Stainless 316L", wash: true, temp: [-40, 85], mount: "m18_barrel", lc: "Active", lead: 5 },
  { cat: "SYN-3RG46-M18", mfr: "Siemens", desc: "Inductive sensor M18, 8 mm (old series)", category: "inductive", principle: "inductive", range: [0, 8], resp: 2, outputs: ["pnp"], supply: "DC", volts: [10, 30], conn: "m12_4", ip: ["IP67"], housing: "Nickel-plated brass", temp: [-25, 70], mount: "m18_barrel", lc: "Discontinued", lead: null },
  { cat: "SYN-DT35-TOF", mfr: "SICK AG", desc: "Time-of-flight distance sensor, analog + IO-Link", category: "laser_distance", principle: "time_of_flight", range: [50, 12000], resp: 2.5, outputs: ["pnp", "io_link", "analog_current", "analog_voltage"], supply: "DC", volts: [12, 30], conn: "m12_5", ip: ["IP65", "IP67"], housing: "Zinc die-cast", temp: [-30, 65], mount: "rectangular_medium", lc: "Active", lead: 20 },
];

interface Site { shelf: { cat: string; qty: number; room: string }[]; installed: { cat: string; machine: string; lc?: string; src?: string }[] }

const SITES: Record<string, Site> = {
  "plant-bottling": {
    shelf: [{ cat: "SYN-O5G-CLR", qty: 2, room: "Main stores" }, { cat: "SYN-E3Z-CLR", qty: 6, room: "Main stores" }],
    installed: [
      { cat: "SYN-WLG16-C69", machine: "Filler 2" },
      { cat: "SYN-PZ-CLRW", machine: "Capper 1", lc: "Discontinued", src: "https://vendor.example/notices/SYN-PZ-CLRW" },
    ],
  },
};

const LABEL: Record<string, string> = { pnp: "PNP", npn: "NPN", io_link: "IO-Link", analog_current: "4-20 mA", analog_voltage: "0-10 V", relay: "relay", push_pull: "push-pull", m12_4: "M12 4-pin", m12_5: "M12 5-pin", m8_4: "M8 4-pin", m8_3: "M8 3-pin", m12: "M12", m8: "M8", cable: "cable" };
const lab = (v: string) => LABEL[v] ?? v.replace(/_/g, " ");
const LADDER: Record<string, number> = { IP65: 5, IP66: 6, IP67: 7, IP68: 8 };
const LC_POINTS: Record<string, number> = { Active: 20, "Active Mature": 10, "End of life": 0 };

function hardChecks(r: Requirement, p: Spec): SpecCheck[] {
  const out: SpecCheck[] = [];
  const src = S(p.cat, p.mfr);
  const add = (field: string, label: string, passed: boolean, required: string, actual: string, spec_field: string) =>
    out.push({ field, label, kind: "hard", passed, required, actual, points: 0, max_points: 0, spec_field, source: src });
  if (r.sensing) add("sensing", "Sensing principle", r.sensing === p.category || r.sensing === p.principle, lab(r.sensing), `${lab(p.category)}, ${lab(p.principle)}`, "category/principle");
  if (r.clear_objects) add("clear_objects", "Detects clear objects", !!p.clear, "Clear objects", p.clear ? "Rated for clear objects" : "Not rated for clear objects", "clear_objects");
  if (r.sensing_range_mm != null) add("range_mm", "Sensing range", p.range[0] <= r.sensing_range_mm && r.sensing_range_mm <= p.range[1], `${r.sensing_range_mm} mm`, `${p.range[0]}-${p.range[1]} mm`, "range_mm");
  if (r.max_response_ms != null) add("response_ms", "Response time", p.resp <= r.max_response_ms, `<= ${r.max_response_ms} ms`, `${p.resp} ms`, "response_ms");
  if (r.output) add("output", "Output", p.outputs.includes(r.output), lab(r.output), p.outputs.map(lab).join(", "), "outputs");
  if (r.supply_type || r.supply_v != null) {
    const ok = (!r.supply_type || p.supply.split("/").includes(r.supply_type)) && (r.supply_v == null || (p.volts[0] <= r.supply_v && r.supply_v <= p.volts[1]));
    add("supply", "Supply voltage", ok, [r.supply_v != null ? `${r.supply_v} V` : "", r.supply_type ?? ""].filter(Boolean).join(" "), `${p.volts[0]}-${p.volts[1]} V ${p.supply}`, "supply_v/supply_type");
  }
  if (r.ip_rating) {
    const ok = r.ip_rating === "IP69K" ? p.ip.includes("IP69K") : p.ip.some((x) => (LADDER[x] ?? 0) >= LADDER[r.ip_rating as string]);
    add("ip", "IP rating", ok, r.ip_rating === "IP69K" ? "IP69K" : `${r.ip_rating} or better`, p.ip.join(", "), "ip");
  }
  if (r.washdown && r.ip_rating !== "IP69K") add("ip", "Washdown (IP69K)", p.ip.includes("IP69K"), "IP69K for washdown", p.ip.join(", "), "ip");
  if (r.ambient_min_c != null || r.ambient_max_c != null) {
    const ok = (r.ambient_min_c == null || p.temp[0] <= r.ambient_min_c) && (r.ambient_max_c == null || r.ambient_max_c <= p.temp[1]);
    add("temperature", "Ambient temperature", ok, `${r.ambient_min_c ?? "…"} to ${r.ambient_max_c ?? "…"} °C`, `${p.temp[0]} to ${p.temp[1]} °C`, "temp_c");
  }
  return out;
}

function softChecks(r: Requirement, p: Spec, lc: string, lcSrc: string, qty: number, machines: string[]): SpecCheck[] {
  const out: SpecCheck[] = [];
  const src = S(p.cat, p.mfr);
  const add = (field: string, label: string, points: number, max: number, required: string, actual: string, spec_field: string, source = src) =>
    out.push({ field, label, kind: "soft", passed: points === max, required, actual, points, max_points: max, spec_field, source });
  if (r.connector) add("connector", "Connector", p.conn === r.connector || p.conn.startsWith(`${r.connector}_`) ? 15 : 0, 15, lab(r.connector), lab(p.conn), "connector");
  if (r.mounting) add("mounting", "Mounting", p.mount === r.mounting ? 10 : 0, 10, lab(r.mounting), lab(p.mount), "mounting");
  if (r.sensing_range_mm != null) add("range_reserve", "Range reserve", r.sensing_range_mm <= 0.7 * p.range[1] ? 15 : 5, 15, "<= 70 % of rated range", `${r.sensing_range_mm} of ${p.range[1]} mm`, "range_mm");
  if (r.max_response_ms != null) add("response_margin", "Response margin", p.resp <= r.max_response_ms / 2 ? 10 : 5, 10, `<= ${r.max_response_ms / 2} ms (half the allowed)`, `${p.resp} ms`, "response_ms");
  if (r.washdown) add("washdown_material", "Washdown housing", p.wash ? 10 : 0, 10, "Stainless 316L or ECOLAB-tested", p.housing, "housing");
  add("lifecycle", "Lifecycle", LC_POINTS[lc] ?? 0, 20, "Active", lc, "lifecycle_status", lcSrc);
  add("on_shelf", "On your shelf", qty ? 15 : 0, 15, "In the plant's storeroom", qty ? `${qty} on the shelf` : "None on the shelf", "storeroom", "Plant storeroom stock");
  add("installed", "Already on other machines", machines.length ? 10 : 0, 10, "Same part already installed", machines.length ? machines.join(", ") : "Not installed in this plant", "installed base", "Plant installed base");
  const lead = p.lead;
  add("lead_time", "Lead time", lead == null ? 0 : lead <= 14 ? 5 : lead <= 30 ? 2 : 0, 5, "<= 14 days", lead == null ? "Not known" : `${lead} days`, "lead_time_days");
  return out;
}

/**
 * The spec-sheet fields of a part on file, for "Find alternative" (?catalog=): principle, first output,
 * connector, mounting and the sensed range. null when the part is not a spec sheet on file. A person
 * checks the fields before matching.
 */
export function specRequirement(catalog: string): Requirement | null {
  const key = catalog.trim().toUpperCase();
  const p = PARTS.find((x) => x.cat.toUpperCase() === key);
  if (!p) return null;
  return {
    sensing: p.principle, output: p.outputs[0], connector: p.conn, mounting: p.mount,
    sensing_range_mm: p.range[1] > 0 ? Math.round(p.range[1] * 0.5 * 10) / 10 : null,
    ...(p.wash ? { washdown: true } : {}), ...(p.clear ? { clear_objects: true } : {}),
  } as Requirement;
}

export function mockMatch(requirement: Requirement, plantId: string | null, limit = 3): SelectionResult {
  if (Object.values(requirement).every((v) => v == null || v === false)) {
    throw new ApiError("VALIDATION_FAILED", "The requirement states nothing to match on.", 422, "req-mock-select-422");
  }
  const site = (plantId && SITES[plantId]) || { shelf: [], installed: [] };
  const effective = { ...requirement };
  const derived = [];
  const calc = derivedResponseMs(requirement.object_speed_m_s, requirement.object_gap_mm);
  if (calc != null) {
    const gap = (requirement.object_gap_mm as number) / (requirement.object_speed_m_s as number);
    derived.push({ field: "max_response_ms", value: calc, source: `Selection policy ${POLICY} (packages/rules/src/rules/selection.py)`,
      text: `A ${requirement.object_gap_mm} mm gap at ${requirement.object_speed_m_s} m/s passes in ${gap} ms; the sensor must switch within half of it, ${calc} ms.` });
    if (requirement.max_response_ms == null || calc < requirement.max_response_ms) effective.max_response_ms = calc;
  }
  const meets: PartResult[] = [];
  const excluded: Excluded[] = [];
  for (const p of PARTS) {
    const shelf = site.shelf.filter((s) => s.cat === p.cat);
    const qty = shelf.reduce((n, s) => n + s.qty, 0);
    const inst = site.installed.filter((i) => i.cat === p.cat);
    const machines = [...new Set(inst.map((i) => i.machine))].sort();
    const rec = inst.find((i) => i.lc);
    const lc = rec?.lc ?? p.lc;
    const lcSrc = rec?.src ?? S(p.cat, p.mfr);
    const from = rec ? "plant record" as const : "datasheet" as const;
    const checks = hardChecks(effective, p);
    if (lc === "Discontinued") checks.push({ field: "lifecycle", label: "Lifecycle", kind: "hard", passed: false, required: "Still sold", actual: "Discontinued", points: 0, max_points: 0, spec_field: "lifecycle_status", source: lcSrc });
    const failed = checks.filter((c) => !c.passed);
    if (failed.length) {
      excluded.push({ catalog_number: p.cat, manufacturer: p.mfr, description: p.desc, failed, on_shelf_qty: qty, lifecycle_status: lc, lifecycle_from: from, source: S(p.cat, p.mfr) });
      continue;
    }
    const all = [...checks, ...softChecks(effective, p, lc, lcSrc, qty, machines)];
    const soft = all.filter((c) => c.kind === "soft");
    const hard = all.filter((c) => c.kind === "hard");
    const why = [];
    if (hard.length) why.push(`Meets all ${hard.length} stated spec lines (${hard.map((c) => c.label).join(", ")}).`);
    if (qty) why.push(`${qty} already on the shelf: no order needed to install one.`);
    if (machines.length) why.push(`Already installed on ${machines.join(", ")}: same spares and settings as today.`);
    for (const c of soft) if (["connector", "mounting", "washdown_material"].includes(c.field) && c.passed) why.push(`${c.label}: ${c.actual}.`);
    const flags = [];
    if (lc === "End of life") flags.push("End of life: buy only with a successor in mind.");
    else if (lc === "Active Mature") flags.push("Active Mature: a successor may be announced; check before standardising on it.");
    if (p.lead == null) flags.push("Lead time not known: ask the distributor.");
    meets.push({ catalog_number: p.cat, manufacturer: p.mfr, description: p.desc, category: p.category, principle: p.principle, meets_spec: true,
      checks: all, score: soft.reduce((n, c) => n + c.points, 0), max_score: soft.reduce((n, c) => n + c.max_points, 0),
      on_shelf_qty: qty, shelf_locations: [...new Set(shelf.map((s) => s.room))].sort(), installed_on: machines,
      lifecycle_status: lc, lifecycle_source: lcSrc, lifecycle_from: from, lead_time_days: p.lead, why, flags, source: S(p.cat, p.mfr) });
  }
  meets.sort((a, b) => b.score - a.score || b.on_shelf_qty - a.on_shelf_qty || b.installed_on.length - a.installed_on.length
    || (a.lead_time_days ?? 1e6) - (b.lead_time_days ?? 1e6) || a.catalog_number.localeCompare(b.catalog_number));
  excluded.sort((a, b) => a.failed.length - b.failed.length || a.catalog_number.localeCompare(b.catalog_number));
  const plant = MOCK_PLANTS.find((p) => p.id === plantId) ?? null;
  return {
    policy_version: POLICY, catalog_version: CATALOG, synthetic_catalog: true, requirement, effective, derived,
    best: meets.slice(0, limit), others: meets.slice(limit), on_shelf: meets.filter((m) => m.on_shelf_qty).map((m) => m.catalog_number),
    excluded, counts: { checked: PARTS.length, meets_spec: meets.length, excluded: excluded.length },
    note: "Spec fit only: every line cites the datasheet field it read. Meeting the spec does not make a part right for a machine; a person confirms the part before it is ordered or installed.",
    plant_id: plant?.id ?? null, plant_name: plant?.name ?? null,
  };
}

/** A small keyword reader standing in for the AI in mock mode. Every field quotes the words it read. */
export function mockPropose(text: string): RequirementProposal {
  const t = text.trim();
  if (!t) throw new ApiError("VALIDATION_FAILED", "Describe what the part or sensor must do.", 422, "req-mock-select-422");
  const fields: FieldProposal[] = [];
  const add = (name: string, value: FieldProposal["value"], m: RegExpMatchArray | null) => {
    if (m && !fields.some((f) => f.name === name)) fields.push({ name, value, quote: m[0].trim(), origin: "ai" });
  };
  const principles: [RegExp, string][] = [[/background[\s-]*suppression/i, "background_suppression"], [/through[\s-]*beam/i, "through_beam"],
    [/retro[\s-]*reflective/i, "retroreflective"], [/\bdiffuse\b/i, "diffuse"], [/\binductive\b/i, "inductive"], [/\bcapacitive\b/i, "capacitive"],
    [/\bultrasonic\b/i, "ultrasonic"], [/laser\s+distance|time[\s-]*of[\s-]*flight/i, "time_of_flight"]];
  for (const [re, v] of principles) { const m = t.match(re); if (m) { add("sensing", v, m); break; } }
  add("clear_objects", true, t.match(/\b(?:clear|transparent|pet|glass)\b(?:[\w\s-]{0,20}?\b(?:bottles?|vials?|film|objects?)\b)?/i));
  let m = t.match(/(\d+(?:\.\d+)?)\s*m\/s/i); if (m) add("object_speed_m_s", Number(m[1]), m);
  m = t.match(/(\d+(?:\.\d+)?)\s*mm\s+gap/i); if (m) add("object_gap_mm", Number(m[1]), m);
  m = t.match(/(\d+(?:\.\d+)?)\s*(mm|m)\s+(?:range|distance|away)/i); if (m) add("sensing_range_mm", Number(m[1]) * (m[2].toLowerCase() === "m" ? 1000 : 1), m);
  const outs: [RegExp, string][] = [[/io[\s-]*link/i, "io_link"], [/\bpnp\b/i, "pnp"], [/\bnpn\b/i, "npn"], [/4\s*-\s*20\s*ma/i, "analog_current"], [/\brelay\b/i, "relay"]];
  for (const [re, v] of outs) { const o = t.match(re); if (o) { add("output", v, o); break; } }
  m = t.match(/(\d+(?:\.\d+)?)\s*v\s*(dc|ac)\b/i) ?? t.match(/(\d+(?:\.\d+)?)\s*v(dc|ac)\b/i);
  if (m) { add("supply_v", Number(m[1]), m); add("supply_type", m[2].toUpperCase(), m); }
  m = t.match(/\bm(8|18|30|12)\s*barrel/i); if (m) add("mounting", `m${m[1]}_barrel`, m);
  m = t.match(/\bm(8|12)\b(?!\s*barrel)/i); if (m) add("connector", `m${m[1]}`, m);
  m = t.match(/\bip\s*(69k|6[5-8])\b/i); if (m) add("ip_rating", `IP${m[1].toUpperCase()}`, m);
  add("washdown", true, t.match(/wash[\s-]*down/i));
  const requirement = Object.fromEntries(fields.map((f) => [f.name, f.value])) as Requirement;
  return { text: t, requirement, fields, dropped: [], ai_status: "used", model: "mock",
    label: "AI suggestion · needs review: check every field before matching",
    note: "Each field quotes the words it came from. Edit anything that is wrong; fixed rules then check spec fit." };
}

export const mockOps = {
  plants: (): SelectionPlant[] => MOCK_PLANTS.map((p) => ({ ...p })),
  options: (): SelectionOptions => ({ ...MOCK_OPTIONS }),
  propose: (text: string, scenario: MockScenario): RequirementProposal => {
    if (scenario === "error") throw new ApiError("SERVICE_UNAVAILABLE", "The selection service is not reachable. Try again in a minute.", 503, "req-mock-select-503");
    return mockPropose(text);
  },
  match: (req: Requirement, plantId: string | null, scenario: MockScenario): SelectionResult => {
    if (scenario === "error") throw new ApiError("SERVICE_UNAVAILABLE", "The selection service is not reachable. Try again in a minute.", 503, "req-mock-select-503");
    return mockMatch(req, plantId);
  },
};
