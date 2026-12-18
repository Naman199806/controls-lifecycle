/** The members table's columns, value only (no JSX) so sort, filter and CSV are unit-tested. The view adds the cells. */
import type { Column } from "@/components/ui/data-table";
import { memberLabel, type MemberProfile } from "./logic";

const ROLE_ORDER: Record<string, number> = { owner: 0, admin: 1, member: 2 };

export const MEMBER_COLUMNS: Column<MemberProfile>[] = [
  { id: "name", header: "Name", pinned: true, phone: 1, value: (m) => memberLabel(m).primary, searchText: (m) => m.email ?? "" },
  { id: "email", header: "Email", phone: 3, value: (m) => m.email?.trim() ?? "" },
  { id: "role", header: "Role", filter: "select", phone: 2, value: (m) => m.role, sortValue: (m) => ROLE_ORDER[m.role] ?? 9 },
  { id: "actions", header: "", sortable: false, noExport: true, value: () => "" },
];
