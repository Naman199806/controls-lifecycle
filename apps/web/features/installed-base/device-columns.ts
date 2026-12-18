/** Columns of a machine's device table, value only (no JSX) so sort, filter and CSV are unit-tested. The view adds the cells. */
import type { Column } from "@/components/ui/data-table";
import { STATUS_RANK } from "../risk/lifecycle";
import type { LifecycleStatus } from "@/components/ui/primitives";
import type { Device } from "@/lib/types";

export interface DeviceContext {
  statusOf: (d: Device) => LifecycleStatus;
  /** The storeroom match of a device: null before a storeroom CSV is matched. */
  spareOf: (d: Device) => "exact" | "series_mismatch" | "no_spare" | null;
}
export const SPARE_TEXT = { exact: "Covered", series_mismatch: "Series mismatch", no_spare: "No spare" } as const;
export const statusText = (s: LifecycleStatus) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** Status sorts worst first (risk order) when ascending, as this screen always did. */
export function deviceColumns(ctx: DeviceContext): Column<Device>[] {
  return [
    { id: "status", header: "Status", phone: 2, filter: "select", value: (d) => statusText(ctx.statusOf(d)), sortValue: (d) => 4 - STATUS_RANK[ctx.statusOf(d)] },
    { id: "catalog", header: "Catalog no.", phone: 1, value: (d) => d.catalog_number, searchText: (d) => d.raw_catalog_number ?? "" },
    { id: "name", header: "Name", pinned: true, value: (d) => d.name, searchText: (d) => d.parent ?? "" },
    { id: "series", header: "Series", defaultHidden: false, value: (d) => d.series ?? "" },
    { id: "firmware", header: "Firmware", value: (d) => d.firmware ?? "" },
    { id: "slot", header: "Slot", numeric: true, value: (d) => d.slot ?? null },
    { id: "address", header: "Address", value: (d) => d.address ?? "" },
    { id: "inhibited", header: "Inhibited", filter: "select", value: (d) => (d.inhibited ? "Inhibited" : "No") },
    { id: "spares", header: "Spares", phone: 3, value: (d) => { const m = ctx.spareOf(d); return m ? SPARE_TEXT[m] : ""; } },
  ];
}
