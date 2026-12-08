/** Shapes of the retrofit API (services/api/src/api/routes/retrofit.py; rules.spare_io and rules.wiring).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type Signal = "DI" | "DO" | "AI" | "AO";
export type Wiring = "sinking" | "sourcing" | "sink_source" | "current" | "voltage" | "current_voltage";
export type ChannelStatus = "free" | "used" | "verify";
export type SensorOutput = "pnp" | "npn" | "push_pull" | "io_link" | "analog_current" | "analog_voltage" | "relay";
export type SensorConnector = "m8_3" | "m8_4" | "m12_4" | "m12_5" | "cable";

export interface Channel {
  channel: number;
  address: string;
  status: ChannelStatus;
  used_by: string[];
  reason: string;
}

export interface IoCard {
  name: string;
  catalog_number: string;
  vendor: string;
  description: string;
  parent: string | null;
  slot: number | null;
  signal: Signal;
  channels: number;
  voltage: string;
  supply_v: [number, number];
  wiring: Wiring;
  wiring_label: string;
  address_style: "rockwell" | "plain";
  evidence: "tags" | "none";
  used: number;
  free: number;
  verify: number;
  channel_list: Channel[];
  source: string;
}

export interface ChannelRef { card: string; channel: number; address: string; status: ChannelStatus }

export interface SpareIo {
  policy_version: string;
  data_version: string;
  synthetic_data: boolean;
  source: string;
  cards: IoCard[];
  unknown_modules: { name: string; catalog_number: string; reason: string }[];
  suggested: ChannelRef | null;
  first_verify: ChannelRef | null;
  counts: { cards: number; free: number; used: number; verify: number };
  note: string;
  machine_id: string;
  machine_name: string;
}

export interface SensorChoice {
  catalog_number: string;
  manufacturer: string;
  description: string;
  category: string;
  outputs: SensorOutput[];
  connector: SensorConnector;
  mounting: string;
  supply_v: [number, number];
  lifecycle_status: string;
}

export interface SensorOptions {
  catalog_version: string;
  synthetic_catalog: boolean;
  sensors: SensorChoice[];
  outputs: SensorOutput[];
  connectors: SensorConnector[];
  mountings: string[];
}

export interface SensorSpec {
  catalog_number: string;
  manufacturer: string;
  description: string;
  output: SensorOutput;
  outputs: SensorOutput[];
  supply_v: [number, number];
  connector: SensorConnector;
  mounting: string | null;
  lifecycle_status: string;
  lead_time_days: number | null;
  source: string;
  from_catalog: boolean;
}

export type TypedSensor = Pick<SensorSpec, "catalog_number" | "manufacturer" | "description" | "output" | "supply_v" | "connector">;

export interface PackRequest {
  card: string;
  channel: number;
  sensor_catalog_number?: string | null;
  sensor_output?: SensorOutput | null;
  sensor?: TypedSensor | null;
  tag_name?: string | null;
}

export interface Check { rule: "signal" | "supply" | "channel"; label: string; passed: boolean; detail: string; source: string }

export interface Wire {
  pin: number | null;
  colour: string;
  colour_code: string;
  purpose: "Supply +" | "Supply 0 V" | "Signal" | "Not used";
  terminal: string | null;
  destination: string;
  note: string;
}

export interface WiringSketch {
  header: string;
  sensor_label: string;
  card_label: string;
  address: string;
  wires: Wire[];
  power_note: string;
  fusing_note: string;
  terminal_note: string;
  notes: string[];
  citations: string[];
}

export interface BomLine {
  item: "sensor" | "cable" | "bracket" | "terminal_fused" | "terminal";
  catalog_number: string;
  manufacturer: string;
  description: string;
  qty: number;
  on_shelf_qty: number;
  shelf_locations: string[];
  lifecycle_status: string;
  lifecycle_from: "plant record" | "datasheet" | "typed";
  lifecycle_source: string;
  lead_time_days: number | null;
  make_option: string | null;
  note: string;
  source: string;
}

export interface PlcNote { documentation_only: true; tag_name: string; address: string; text: string }

export interface RetrofitPack {
  policy_version: string;
  header: string;
  card: string;
  card_catalog_number: string;
  channel: Channel;
  sensor: SensorSpec;
  checks: Check[];
  signal_ok: boolean;
  sketch: WiringSketch;
  bom: BomLine[];
  plc_note: PlcNote;
  warnings: string[];
  accessories_version: string;
  synthetic_data: boolean;
  machine_id: string;
  machine_name: string;
  svg: string;
  proposal_inputs: Record<string, unknown>;
}
