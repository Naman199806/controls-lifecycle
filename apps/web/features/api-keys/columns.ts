/** The API keys table's columns, value only (no JSX) so sort, filter and CSV are unit-tested. The view adds the cells. */
import type { Column } from "@/components/ui/data-table";
import type { Translate } from "../../lib/i18n/locale";
import type { ApiKey } from "../../lib/types";
import { isRevoked, lastUsedLabel, linesLabel } from "./logic";

export const keyStatus = (k: ApiKey, t: Translate) => t(isRevoked(k) ? "apikeys.revoked" : "apikeys.active");

export function keyColumns(t: Translate, lineNames: ReadonlyMap<string, string> = new Map()): Column<ApiKey>[] {
  const lines = (k: ApiKey) => linesLabel(k, lineNames, t) ?? "";
  return [
    { id: "name", header: t("apikeys.name"), pinned: true, phone: 1, filter: "text", value: (k) => k.name },
    { id: "prefix", header: t("apikeys.prefix"), value: (k) => `${k.prefix}…` },
    { id: "scopes", header: t("apikeys.scopes"), sortable: false, value: (k) => k.scopes.join(" "), searchText: (k) => k.scopes.join(" ") },
    { id: "lines", header: t("apikeys.lines"), phone: 3, value: lines, searchText: lines },
    { id: "last_used", header: t("apikeys.last_used"), value: (k) => lastUsedLabel(k, t), sortValue: (k) => k.last_used_at ?? "" },
    { id: "status", header: t("apikeys.status"), filter: "select", phone: 2, value: (k) => keyStatus(k, t) },
    { id: "actions", header: "", sortable: false, noExport: true, value: () => "" },
  ];
}
