/** The admin Papercuts table's columns, value only (no JSX), so sort, filter and CSV are unit-tested. */
import type { Column } from "@/components/ui/data-table";
import { STATUS_LABEL } from "./logic";
import type { Papercut } from "./types";

export const PAPERCUT_COLUMNS: Column<Papercut>[] = [
  { id: "text", header: "What got in the way", pinned: true, phone: 1, filter: "text", value: (p) => p.text },
  { id: "status", header: "Status", filter: "select", phone: 2, value: (p) => STATUS_LABEL[p.status] },
  { id: "page", header: "Page", phone: 3, filter: "text", value: (p) => p.page },
  { id: "role", header: "Role", filter: "select", value: (p) => p.role },
  { id: "created", header: "Sent", date: true, value: (p) => p.created_at },
  { id: "reply", header: "Reply", value: (p) => p.reply ?? "" },
  { id: "actions", header: "", sortable: false, noExport: true, value: () => "" },
];
