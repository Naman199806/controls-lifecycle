/**
 * Offline stand-in for the retrofit API (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only:
 * the cards mirror packages/rules/tests/fixtures/retrofit_cell.L5X as rules.spare_io reads it, and the
 * sensors are a subset of data/selection/parts.yml. mockPack mirrors rules.wiring (retrofit-1.0.0) so the
 * screen looks like the real output. `?mock=error|loading|empty` on the page shows the other states.
 */
import { ApiError } from "../../lib/api/client";
import { HEADER, defaultTagName, lcFirst, outputFits, outputLabel, tagNameProblem } from "./logic";
import type {
  BomLine, Channel, ChannelStatus, Check, IoCard, PackRequest, RetrofitPack, SensorChoice, SensorOptions, SensorSpec, Signal, SpareIo,
  Wire, Wiring,
} from "./types";

export type MockScenario = "data" | "error" | "loading" | "empty";

export function scenarioFrom(value: string | null | undefined): MockScenario {
  return value === "error" || value === "loading" || value === "empty" ? value : "data";
}

const DS = "https://datasheets.example";
const NO_TAGS = "No tag or alias data for this controller (only L5X exports carry it): check the drawings and the card's LEDs on site.";
const WIRING_LABEL: Record<Wiring, string> = {
  sinking: "Sinking input (pair with PNP sensors)", sourcing: "Sourcing input (pair with NPN sensors)",
  sink_source: "Sink/source input (common decides: 0 V for PNP, +24 V for NPN)", current: "Analog current",
  voltage: "Analog voltage", current_voltage: "Analog current or voltage",
};

function card(name: string, catalog: string, slot: number, signal: Signal, channels: number, wiring: Wiring, description: string,
  used: Record<number, string[]>, other?: { reason: string }): IoCard {
  const dir = signal === "DI" || signal === "AI" ? "I" : "O";
  const list: Channel[] = Array.from({ length: channels }, (_, ch) => {
    const address = `Local:${slot}:${dir}.${signal === "AI" || signal === "AO" ? `Ch${ch}Data` : `Data.${ch}`}`;
    const by = used[ch];
    let status: ChannelStatus = "free";
    let reason = "No tag, alias or logic reference in the imported program.";
    if (by) { status = "used"; reason = "Referenced in the program."; } else if (other) { status = "verify"; reason = other.reason; }
    return { channel: ch, address, status, used_by: by ?? [], reason };
  });
  return {
    name, catalog_number: `${catalog}/A`, vendor: "Rockwell Automation", description, parent: "Local", slot, signal, channels,
    voltage: "24 V DC", supply_v: [10, 31.2], wiring, wiring_label: signal === "DO" ? "Sourcing output (switches +24 V)" : WIRING_LABEL[wiring],
    address_style: "rockwell", evidence: "tags", used: list.filter((c) => c.status === "used").length,
    free: list.filter((c) => c.status === "free").length, verify: list.filter((c) => c.status === "verify").length,
    channel_list: list, source: `${DS}/rockwell-automation/${catalog}.pdf`,
  };
}

const CARDS: IoCard[] = [
  card("DI_Slot1", "1756-IB16", 1, "DI", 16, "sinking", "16-pt 24 V DC sinking input", {
    0: ["MainProgram/Main rung 0"], 1: ["MainProgram/Main rung 0 (via Cap_Present)", "Alias Cap_Present"],
    3: ["Alias Guard_Closed"], 15: ["MainProgram/Main rung 2"],
  }),
  card("DO_Slot2", "1756-OB16E", 2, "DO", 16, "sourcing", "16-pt 24 V DC sourcing output, electronically fused",
    { 0: ["MainProgram/Main rung 0"], 7: ["MainProgram/Main rung 2"] }),
  card("AI_Slot3", "1756-IF8", 3, "AI", 8, "current_voltage", "8-ch analog input, current or voltage", { 0: ["Alias Torque_Raw"] }),
  card("DI_Slot4", "1756-IB16", 4, "DI", 16, "sinking", "16-pt 24 V DC sinking input", {},
    { reason: "The program reads or writes the whole input word of this card, so any channel may be in use. (MainProgram/Main rung 1)" }),
  card("DI_Slot5", "1756-IB16", 5, "DI", 16, "sinking", "16-pt 24 V DC sinking input", {},
    { reason: "Card is inhibited in the program: check whether it is installed and wired before use." }),
  card("DI_Slot6", "1756-IV16", 6, "DI", 16, "sourcing", "16-pt 24 V DC sourcing input", {}),
];

export const MOCK_IO: SpareIo = {
  policy_version: "spare-io-1.0.0", data_version: "io-modules-0.1.0-synthetic", synthetic_data: true,
  source: "L5X program Capper_Cell", cards: CARDS,
  unknown_modules: [{ name: "Weigher", catalog_number: "SYN-WEIGH-9", reason: "Not in the I/O module list (not an I/O card, or not on file yet): channels not listed." }],
  suggested: { card: "DI_Slot1", channel: 2, address: "Local:1:I.Data.2", status: "free" }, first_verify: null,
  counts: {
    cards: CARDS.length, free: CARDS.reduce((n, c) => n + c.free, 0), used: CARDS.reduce((n, c) => n + c.used, 0),
    verify: CARDS.reduce((n, c) => n + c.verify, 0),
  },
  note: "Free means no tag, alias or logic reference in the imported program. Check the terminal for an existing wire before use. Anything else is marked verify on site, never guessed free.",
  machine_id: "", machine_name: "",
};

/** A machine whose only export is an AML file: no tag data, so nothing is shown as free. */
export function mockNoTags(io: SpareIo): SpareIo {
  const cards = io.cards.map((c) => {
    const list = c.channel_list.map((ch) => ({ ...ch, status: "verify" as const, used_by: [], reason: NO_TAGS }));
    return { ...c, evidence: "none" as const, channel_list: list, used: 0, free: 0, verify: list.length };
  });
  return { ...io, cards, suggested: null, counts: { cards: cards.length, free: 0, used: 0, verify: cards.reduce((n, c) => n + c.verify, 0) } };
}

const sensor = (s: Omit<SensorChoice, "category"> & { category?: string }): SensorChoice => ({ category: "inductive", ...s });

export const MOCK_SENSORS: SensorOptions = {
  catalog_version: "selection-parts-0.1.0-synthetic", synthetic_catalog: true,
  outputs: ["pnp", "npn", "push_pull", "io_link", "analog_current", "analog_voltage", "relay"],
  connectors: ["m8_3", "m8_4", "m12_4", "m12_5", "cable"],
  mountings: ["m8_barrel", "m12_barrel", "m18_barrel", "m30_barrel", "rectangular_small", "rectangular_medium"],
  sensors: [
    sensor({ catalog_number: "SYN-IME18-08P", manufacturer: "SICK AG", description: "Inductive sensor M18, flush, 8 mm", outputs: ["pnp"], connector: "m12_4", mounting: "m18_barrel", supply_v: [10, 30], lifecycle_status: "Active" }),
    sensor({ catalog_number: "SYN-NBB8-18GM", manufacturer: "Pepperl+Fuchs", description: "Inductive sensor M18, 8 mm, NPN", outputs: ["npn"], connector: "m12_4", mounting: "m18_barrel", supply_v: [10, 30], lifecycle_status: "Active" }),
    sensor({ catalog_number: "SYN-IFS-M12-SS", manufacturer: "ifm electronic", description: "Inductive sensor M12, stainless, washdown", outputs: ["pnp", "io_link"], connector: "m12_4", mounting: "m12_barrel", supply_v: [10, 36], lifecycle_status: "Active" }),
    sensor({ catalog_number: "SYN-PZ-CLRW", category: "photoelectric", manufacturer: "Keyence Corporation", description: "Clear-object retroreflective sensor, washdown housing", outputs: ["pnp", "npn"], connector: "m12_4", mounting: "rectangular_small", supply_v: [12, 24], lifecycle_status: "Active" }),
    sensor({ catalog_number: "SYN-O6H-BGS", category: "photoelectric", manufacturer: "ifm electronic", description: "Diffuse sensor with background suppression", outputs: ["pnp"], connector: "m8_3", mounting: "rectangular_small", supply_v: [10, 30], lifecycle_status: "Active" }),
    sensor({ catalog_number: "SYN-UC500-M30", category: "ultrasonic", manufacturer: "Pepperl+Fuchs", description: "Ultrasonic sensor M30, analog", outputs: ["pnp", "analog_current"], connector: "m12_5", mounting: "m30_barrel", supply_v: [10, 30], lifecycle_status: "Active" }),
  ],
};

const SHELF: Record<string, { qty: number; where: string }> = {
  "SYN-IME18-08P": { qty: 2, where: "Main stores" },
  "SYN-TB-2.5": { qty: 50, where: "Electrical cabinet stock" },
  "SYN-CBL-M12A4-5M": { qty: 4, where: "Electrical cabinet stock" },
};

const PINS: Record<string, [number | null, string, string][]> = {
  m12_4: [[1, "brown", "BN"], [2, "white", "WH"], [3, "blue", "BU"], [4, "black", "BK"]],
  m12_5: [[1, "brown", "BN"], [2, "white", "WH"], [3, "blue", "BU"], [4, "black", "BK"], [5, "grey", "GY"]],
  m8_4: [[1, "brown", "BN"], [2, "white", "WH"], [3, "blue", "BU"], [4, "black", "BK"]],
  m8_3: [[1, "brown", "BN"], [3, "blue", "BU"], [4, "black", "BK"]],
  cable: [[null, "brown", "BN"], [null, "blue", "BU"], [null, "black", "BK"]],
};
const CABLE: Record<string, string> = { m12_4: "SYN-CBL-M12A4-5M", m12_5: "SYN-CBL-M12A5-5M", m8_3: "SYN-CBL-M8-3-5M", m8_4: "SYN-CBL-M8-4-5M" };
const BRACKET: Record<string, [string, string]> = {
  m8_barrel: ["SYN-BRK-M8", "/cad?template=l_bracket&size=M8"], m12_barrel: ["SYN-BRK-M12", "/cad?template=l_bracket&size=M12"],
  m18_barrel: ["SYN-BRK-M18", "/cad?template=l_bracket&size=M18"], m30_barrel: ["SYN-BRK-M30", "/cad?template=l_bracket&size=M30"],
  rectangular_small: ["SYN-BRK-RECT-S", "/cad?template=mounting_plate"], rectangular_medium: ["SYN-BRK-RECT-M", "/cad?template=mounting_plate"],
};
const IEC = "IEC 61131-2 (digital input types: a sinking input pairs with a PNP/current-sourcing sensor)";

function line(item: BomLine["item"], catalog: string, description: string, qty: number, extra: Partial<BomLine> = {}): BomLine {
  const s = SHELF[catalog];
  return {
    item, catalog_number: catalog, manufacturer: "Generic", description, qty, on_shelf_qty: s?.qty ?? 0,
    shelf_locations: s ? [s.where] : [], lifecycle_status: "Active", lifecycle_from: "datasheet",
    lifecycle_source: `${DS}/generic/${catalog}.pdf`, lead_time_days: null, make_option: null, note: "",
    source: `${DS}/generic/${catalog}.pdf`, ...extra,
  };
}

/** Mirrors rules.wiring.build_retrofit_pack for the mock cards. Throws ApiError(422) like the API. */
export function mockPack(machineId: string, machineName: string, req: PackRequest): RetrofitPack {
  const fail = (msg: string) => { throw new ApiError("HTTP_422", msg, 422, "mock-request"); };
  const c = MOCK_IO.cards.find((x) => x.name === req.card) ?? fail(`${req.card} is not a known I/O card on this machine.`);
  const ch = c.channel_list[req.channel] ?? fail(`${c.name} has channels 0-${c.channels - 1}, not ${req.channel}.`);
  if (ch.status === "used") fail(`${ch.address} is already used (${ch.used_by.join("; ")}): choose a free channel.`);
  if (req.tag_name && tagNameProblem(req.tag_name)) fail(`Tag name: ${tagNameProblem(req.tag_name)}`);

  let s: SensorSpec;
  if (req.sensor) {
    s = { ...req.sensor, outputs: [], mounting: null, lifecycle_status: "Unknown", lead_time_days: null, source: "Typed in by the engineer", from_catalog: false };
  } else {
    const p = MOCK_SENSORS.sensors.find((x) => x.catalog_number === req.sensor_catalog_number)
      ?? fail(`${req.sensor_catalog_number} is not in the sensor spec catalog: type its details in instead.`);
    s = {
      catalog_number: p.catalog_number, manufacturer: p.manufacturer, description: p.description, output: req.sensor_output ?? p.outputs[0],
      outputs: p.outputs, supply_v: p.supply_v, connector: p.connector, mounting: p.mounting, lifecycle_status: p.lifecycle_status,
      lead_time_days: 3, source: `${DS}/${p.catalog_number}.pdf`, from_catalog: true,
    };
  }
  const fits = outputFits(c.signal, c.wiring, s.output);
  const need = s.output === "npn" ? "sourcing (NPN)" : "sinking (PNP)";
  const checks: Check[] = [
    {
      rule: "signal", label: "Output type vs card", passed: fits, source: `${IEC}; card datasheet ${c.source}; sensor datasheet ${s.source}`,
      detail: fits ? `${outputLabel(s.output)} output fits a ${lcFirst(c.wiring_label)}.`
        : `${outputLabel(s.output)} output will not switch a ${lcFirst(c.wiring_label)}: use a ${need} card or the sensor's other output type.`,
    },
    {
      rule: "supply", label: "Supply voltage", passed: s.supply_v[0] <= 24 && 24 <= s.supply_v[1],
      detail: `Card circuit ${c.voltage}; sensor accepts ${s.supply_v[0]}-${s.supply_v[1]} V.`, source: `card datasheet ${c.source}; sensor datasheet ${s.source}`,
    },
  ];
  const analog = s.output === "analog_current" || s.output === "analog_voltage";
  const pins = PINS[s.connector];
  const sig = analog && pins.some((p) => p[2] === "WH") ? "WH" : "BK";
  const order: Record<string, number> = { BN: 0, BU: 1, [sig]: 2 };
  let n = 0;
  const wires: Wire[] = [...pins].sort((a, b) => (order[a[2]] ?? 9) - (order[b[2]] ?? 9) || (a[0] ?? 0) - (b[0] ?? 0)).map(([pin, colour, code]) => {
    if (code === "BN") return { pin, colour, colour_code: code, purpose: "Supply +", terminal: `X-NEW:${++n}`, destination: "+24 V DC (fused, from the machine's control supply)", note: "" };
    if (code === "BU") return { pin, colour, colour_code: code, purpose: "Supply 0 V", terminal: `X-NEW:${++n}`, destination: "0 V DC (same supply as the card's common)", note: "" };
    if (code === sig) return { pin, colour, colour_code: code, purpose: "Signal", terminal: `X-NEW:${++n}`, destination: `${c.name} · ${ch.address}`, note: analog ? "Analog output pin differs between makers: check the sensor datasheet before wiring." : "" };
    return { pin, colour, colour_code: code, purpose: "Not used", terminal: null, destination: "Not connected", note: "Insulate and park the core." };
  });
  const bom: BomLine[] = [
    { ...line("sensor", s.catalog_number, s.description, 1), manufacturer: s.manufacturer, lifecycle_status: s.lifecycle_status,
      lifecycle_from: s.from_catalog ? "datasheet" : "typed", lifecycle_source: s.source, lead_time_days: s.lead_time_days,
      note: "A person confirms the sensor before it is ordered or installed.", source: s.source },
  ];
  if (CABLE[s.connector]) bom.push(line("cable", CABLE[s.connector], `Cable ${s.connector.toUpperCase().replace("_", " ")}-pin female, PUR, 5 m, open end`, 1, { note: "Length is a default: measure the route." }));
  if (s.mounting && BRACKET[s.mounting]) {
    const [cat, make] = BRACKET[s.mounting];
    bom.push(line("bracket", cat, `Mounting bracket, stainless (${s.mounting.replace("_", " ")})`, 1, { make_option: make, note: "Or make one with the bracket generator." }));
  }
  bom.push(line("terminal_fused", "SYN-TB-FUSE-5x20", "Fuse terminal block for 5x20 mm fuse, DIN rail, with LED", 1, { note: "Only when no protected +24 V point is free." }));
  bom.push(line("terminal", "SYN-TB-2.5", "Feed-through terminal block, 2.5 mm², DIN rail", 2, { note: "0 V and signal." }));

  const tag = req.tag_name?.trim() || defaultTagName(c.name, ch.channel);
  const desc = `${s.description || "Sensor"} ${s.catalog_number}${s.manufacturer ? ` (${s.manufacturer})` : ""}`;
  const warnings = [
    ...(ch.status === "verify" ? [`${ch.address}: verify on site before use. ${ch.reason}`] : []),
    ...checks.filter((k) => !k.passed).map((k) => `Does not fit: ${k.detail}`),
  ];
  return {
    policy_version: "retrofit-1.0.0", header: HEADER, card: c.name, card_catalog_number: c.catalog_number, channel: ch, sensor: s, checks,
    signal_ok: checks.every((k) => k.passed),
    sketch: {
      header: HEADER, sensor_label: `${s.manufacturer ? `${s.manufacturer} ` : ""}${s.catalog_number}`,
      card_label: `${c.name} on ${machineName} (${c.catalog_number}, ${c.wiring_label})`, address: ch.address, wires,
      power_note: `Sensor supply ${s.supply_v[0]}-${s.supply_v[1]} V DC; card circuit ${c.voltage}.`,
      fusing_note: "Take +24 V from a fused or circuit-breaker protected 24 V DC distribution point shown on the machine's drawings. The fuse terminal in the bill of materials is for when no protected point is free; size the fuse to the drawing and the sensor's current, not to this sketch.",
      terminal_note: "Terminal numbers are placeholders: use the next free terminals shown on the machine's drawing.",
      notes: ["Terminal numbers are placeholders: use the next free terminals shown on the machine's drawing."],
      citations: [IEC, "IEC 60947-5-2 (proximity switches: wire colours BN +, BU 0 V, BK output, WH second output)",
        "IEC 61076-2-101 (M12 A-coded connector pin numbering)", `Card datasheet: ${c.source}`, `Sensor datasheet: ${s.source}`,
        "Retrofit policy retrofit-1.0.0 (packages/rules/src/rules/wiring.py)"],
    },
    bom,
    plc_note: {
      documentation_only: true, tag_name: tag, address: ch.address,
      text: "Documentation only: not a download. Nothing here is sent to a controller.\nAdd by hand in the PLC software after the wiring is checked against the drawings.\n"
        + `Studio 5000, controller-scoped tag:\n  Tag name: ${tag}\n  Type: Alias\n  Alias for: ${ch.address}\n  Description: ${desc}\n`,
    },
    warnings, accessories_version: "retrofit-accessories-0.1.0-synthetic", synthetic_data: true, machine_id: machineId, machine_name: machineName,
    svg: "", proposal_inputs: { kind: "retrofit_pack", card: c.name, channel: ch.channel, sensor: s.catalog_number },
  };
}
