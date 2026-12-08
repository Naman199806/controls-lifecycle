/** Pure helpers for the retrofit page. The decisions themselves come from the API (rules.spare_io and
 *  rules.wiring); these mirror them only to pick a default channel, label things and check the form. */
import type {
  BomLine, ChannelRef, ChannelStatus, IoCard, PackRequest, SensorConnector, SensorOutput, Signal, TypedSensor, Wiring,
} from "./types";

export const HEADER = "Draft for a qualified electrician. Verify against the machine's electrical drawings.";

export const STATUS_LABEL: Record<ChannelStatus, string> = { free: "Free", used: "In use", verify: "Verify on site" };

const OUTPUT_LABEL: Record<SensorOutput, string> = {
  pnp: "PNP", npn: "NPN", push_pull: "Push-pull", io_link: "IO-Link (SIO, PNP)", analog_current: "4-20 mA",
  analog_voltage: "0-10 V", relay: "Relay contact",
};
const CONNECTOR_LABEL: Record<SensorConnector, string> = {
  m8_3: "M8 3-pin", m8_4: "M8 4-pin", m12_4: "M12 4-pin A-coded", m12_5: "M12 5-pin A-coded", cable: "Flying lead cable",
};
const BOM_LABEL: Record<BomLine["item"], string> = {
  sensor: "Sensor", cable: "Cable", bracket: "Bracket", terminal_fused: "Fuse terminal", terminal: "Terminal",
};

export const outputLabel = (o: SensorOutput | string) => OUTPUT_LABEL[o as SensorOutput] ?? o;
export const connectorLabel = (c: SensorConnector | string) => CONNECTOR_LABEL[c as SensorConnector] ?? c;
export const bomLabel = (i: BomLine["item"]) => BOM_LABEL[i] ?? i;

/** Wire colours for the sketch (IEC 60947-5-2 codes). */
export const WIRE_HEX: Record<string, string> = { BN: "#7a4a21", BU: "#1f5fbf", BK: "#1b1d21", WH: "#9aa0a6", GY: "#6b7280" };
export const wireHex = (code: string) => WIRE_HEX[code] ?? "#1b1d21";

/** Mirrors rules.spare_io.output_fits (IEC 61131-2): only used to pick a default channel. */
export function outputFits(signal: Signal, wiring: Wiring, output: SensorOutput | null): boolean {
  if (output === null) return signal === "DI" || signal === "AI";
  if (output === "analog_current" || output === "analog_voltage") {
    if (signal !== "AI") return false;
    return wiring === "current_voltage" || wiring === (output === "analog_current" ? "current" : "voltage");
  }
  if (signal !== "DI") return false;
  if (output === "pnp" || output === "io_link") return wiring === "sinking" || wiring === "sink_source";
  if (output === "npn") return wiring === "sourcing" || wiring === "sink_source";
  return output === "push_pull" || output === "relay";
}

/** Cards a sensor can go on (inputs), in the API's order. */
export const inputCards = (cards: IoCard[]) => cards.filter((c) => c.signal === "DI" || c.signal === "AI");

/** First free channel that fits the output; else the first one to verify on site; else null. */
export function firstChannel(cards: IoCard[], output: SensorOutput | null): ChannelRef | null {
  let verify: ChannelRef | null = null;
  for (const card of cards) {
    if (!outputFits(card.signal, card.wiring, output)) continue;
    for (const ch of card.channel_list) {
      if (ch.status === "free") return { card: card.name, channel: ch.channel, address: ch.address, status: "free" };
      if (ch.status === "verify" && !verify) verify = { card: card.name, channel: ch.channel, address: ch.address, status: "verify" };
    }
  }
  return verify;
}

/** The first channel on one card that is not in use (free first). */
export function firstOnCard(card: IoCard): number | null {
  const free = card.channel_list.find((c) => c.status === "free");
  if (free) return free.channel;
  return card.channel_list.find((c) => c.status === "verify")?.channel ?? null;
}

const TAG = /^[A-Za-z_][A-Za-z0-9_]{0,39}$/;

/** Same rule as rules.wiring: letters, digits and single _, starts with a letter or _, <= 40, no trailing _. */
export function tagNameProblem(name: string): string | null {
  const n = name.trim();
  if (!n) return null; // optional: the API picks a default
  if (n.length > 40) return "Use at most 40 characters.";
  if (!TAG.test(n) || n.includes("__") || n.endsWith("_")) {
    return "Start with a letter or _, use letters, digits and single _ only, and do not end with _.";
  }
  return null;
}

export function defaultTagName(card: string, channel: number): string {
  let n = `New_Sensor_${card}_${channel}`.replace(/[^A-Za-z0-9_]/g, "_").replace(/_+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  if (!/^[A-Za-z_]/.test(n)) n = `New_Sensor_${channel}`;
  return n;
}

export interface TypedForm { catalog_number: string; manufacturer: string; description: string; output: SensorOutput; supply_min: string; supply_max: string; connector: SensorConnector }

export const emptyTyped: TypedForm = {
  catalog_number: "", manufacturer: "", description: "", output: "pnp", supply_min: "10", supply_max: "30", connector: "m12_4",
};

export function typedSensor(f: TypedForm): { sensor: TypedSensor | null; error: string | null } {
  if (!f.catalog_number.trim()) return { sensor: null, error: "Enter the sensor's catalog number." };
  const lo = Number(f.supply_min);
  const hi = Number(f.supply_max);
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || lo <= 0 || lo > hi) {
    return { sensor: null, error: "Supply range must be two volt values, minimum first." };
  }
  return {
    sensor: {
      catalog_number: f.catalog_number.trim(), manufacturer: f.manufacturer.trim(), description: f.description.trim(),
      output: f.output, supply_v: [lo, hi], connector: f.connector,
    },
    error: null,
  };
}

export function packRequest(card: string, channel: number, sensor: { catalog: string; output: SensorOutput } | TypedSensor,
  tagName: string): PackRequest {
  const tag = tagName.trim() || null;
  if ("catalog" in sensor) return { card, channel, sensor_catalog_number: sensor.catalog, sensor_output: sensor.output, tag_name: tag };
  return { card, channel, sensor, tag_name: tag };
}

export function shelfText(b: BomLine): string {
  if (!b.on_shelf_qty) return "None on the shelf";
  const where = b.shelf_locations.length ? ` (${b.shelf_locations.join(", ")})` : "";
  return `${b.on_shelf_qty} on the shelf${where}`;
}

/** How many of the line still have to be bought (never negative). */
export const toBuy = (b: BomLine) => Math.max(0, b.qty - b.on_shelf_qty);

export function filenameFrom(disposition: string | null, fallback: string): string {
  const m = disposition?.match(/filename="?([^";]+)"?/i);
  return m ? m[1] : fallback;
}

/** Lower-case the first letter only, so "PNP" and "NPN" keep their case mid-sentence. */
export const lcFirst = (s: string) => s.slice(0, 1).toLowerCase() + s.slice(1);
