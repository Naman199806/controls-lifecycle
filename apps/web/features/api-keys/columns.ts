/** The API keys table's columns, value only (no JSX) so sort, filter and CSV are unit-tested. The view adds the cells. */
import type { Column } from "@/components/ui/data-table";
import type { ApiKey } from "../../lib/types";
import { isRevoked, lastUsedLabel } from "./logic";

export const keyStatus = (k: ApiKey) => (isRevoked(k) ? "Revoked" : "Active");

export const KEY_COLUMNS: Column<ApiKey>[] = [
  { id: "name", header: "Name", pinned: true, phone: 1, filter: "text", value: (k) => k.name },
  { id: "prefix", header: "Prefix", value: (k) => `${k.prefix}…` },
  { id: "scopes", header: "Scopes", sortable: false, phone: 3, value: (k) => k.scopes.join(" "), searchText: (k) => k.scopes.join(" ") },
  { id: "last_used", header: "Last used", value: (k) => lastUsedLabel(k), sortValue: (k) => k.last_used_at ?? "" },
  { id: "status", header: "Status", filter: "select", phone: 2, value: keyStatus },
  { id: "actions", header: "", sortable: false, noExport: true, value: () => "" },
];
