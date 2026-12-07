// Mirrors the Ingest API response contract (tasks/04-ingest-api.md, services/api README).
// Device fields mirror parser.l5x.Device.

export type SourceType = "l5x" | "aml" | "csv";

export interface Controller {
  name: string;
  processor_type: string | null;
  firmware: string | null;
}

export interface Device {
  name: string;
  catalog_number: string;
  series: string | null;
  raw_catalog_number: string;
  vendor: string;
  firmware: string | null;
  parent: string | null;
  slot: number | null;
  address: string | null;
  keying: string | null;
  inhibited: boolean;
  is_controller: boolean;
}

export interface IngestResult {
  source_type: SourceType;
  controller: Controller;
  devices: Device[];
  warnings: string[];
}
