/**
 * Walkdown API shapes (services/api/src/api/routes/walkdowns.py).
 * Hand-written until the router is registered in api.main and contracts/openapi.json is
 * regenerated (PR integration note); then these become aliases of lib/api/schema.d.ts.
 */
export type ObservationKind = "confirm" | "wrong_part" | "missing" | "add_device" | "spares" | "note" | "nameplate";
export type ObservationOrigin = "person" | "nameplate_ai";

export interface Walkdown {
  id: string;
  machine_id: string;
  status: "open" | "finished";
  started_by?: string | null;
  started_at: string;
  finished_at?: string | null;
  observation_count: number;
}

export interface ObservationIn {
  id: string;
  kind: ObservationKind;
  observed_at: string;
  device_id?: string | null;
  seen_catalog_number?: string | null;
  device_name?: string | null;
  cabinet?: string | null;
  spares_on_shelf?: number | null;
  note?: string | null;
  origin?: ObservationOrigin;
  confidence?: number | null;
}

export interface ObservationOut extends ObservationIn {
  walkdown_id: string;
  origin: ObservationOrigin;
  seen_catalog_base?: string | null;
  seen_series?: string | null;
  observed_by?: string | null;
  recorded_at: string;
}

export interface RecordResult {
  accepted: string[];
  duplicates: string[];
}

export interface Page<T> {
  items: T[];
  next_cursor?: string | null;
}
