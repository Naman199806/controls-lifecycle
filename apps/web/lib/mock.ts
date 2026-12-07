import type { Device, IngestResult } from "./types";

const base = {
  vendor: "Rockwell Automation",
  parent: "Local" as string | null,
  address: null as string | null,
  keying: "CompatibleModule" as string | null,
  inhibited: false,
  is_controller: false,
};

const d = (o: Partial<Device> & Pick<Device, "name" | "catalog_number" | "raw_catalog_number">): Device => ({
  series: null,
  firmware: null,
  slot: null,
  ...base,
  ...o,
});

export const MOCK_RESULT: IngestResult = {
  source_type: "l5x",
  controller: { name: "Filler_Line3", processor_type: "1756-L61", firmware: "20.011" },
  devices: [
    d({ name: "Local", catalog_number: "1756-L61", raw_catalog_number: "1756-L61", firmware: "20.011", parent: "Local", slot: 0, keying: "ExactMatch", is_controller: true }),
    d({ name: "ENET_1", catalog_number: "1756-ENBT", series: "A", raw_catalog_number: "1756-ENBT/A", firmware: "6.001", slot: 1, address: "192.168.1.11" }),
    d({ name: "DI_Slot2", catalog_number: "1756-IB16", series: "A", raw_catalog_number: "1756-IB16/A", firmware: "3.001", slot: 2 }),
    d({ name: "DO_Slot3", catalog_number: "1756-OB16E", series: "A", raw_catalog_number: "1756-OB16E/A", firmware: "3.002", slot: 3, keying: "Disabled", inhibited: true }),
    d({ name: "Filler_VFD", catalog_number: "20G1ANC022JN0NNNNN", raw_catalog_number: "20G1ANC022JN0NNNNN", firmware: "11.001", parent: "ENET_1", address: "192.168.1.50" }),
  ],
  warnings: [],
};
