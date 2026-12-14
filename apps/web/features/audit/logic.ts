/** Audit screen helpers (brief 206): areas to filter by, and how a row's device and before/after read. Pure and unit-tested. */

/** An area is a quick filter: it fills the search box with a word every request or event in that area contains. */
export const AREAS = [
  { id: "tickets", label: "Tickets", q: "ticket" },
  { id: "line_book", label: "Line book", q: "book" },
  { id: "routing", label: "Teams and routing", q: "routing" },
  { id: "permissions", label: "Permissions", q: "permission" },
  { id: "connections", label: "Connections", q: "connection" },
  { id: "links", label: "Board and guest links", q: "link" },
] as const;

export function areaSearch(id: string): string | undefined {
  return AREAS.find((a) => a.id === id)?.q;
}

const DEVICE: Record<string, string> = { phone: "Phone", tablet: "Tablet", desktop: "Computer", script: "Script", unknown: "Unknown device" };

export function deviceLabel(d: unknown): string {
  return typeof d === "string" ? DEVICE[d] ?? "" : "";
}

function summary(v: unknown): string {
  if (!v || typeof v !== "object") return "";
  return Object.entries(v as Record<string, unknown>)
    .map(([k, x]) => `${k.replace(/_/g, " ")} ${Array.isArray(x) ? x.join(", ") || "none" : String(x)}`).join(", ");
}

/** Lines to show under a row: device and address, then what changed (before and after). */
export function detailParts(d: Record<string, unknown>): string[] {
  const out: string[] = [];
  const device = deviceLabel(d.device);
  const where = [device, typeof d.ip === "string" ? d.ip : ""].filter(Boolean).join(" · ");
  if (where) out.push(where);
  const before = summary(d.before);
  const after = summary(d.after);
  if (before) out.push(`before: ${before}`);
  if (after) out.push(`after: ${after}`);
  if (d.refused) out.push(`refused: ${String(d.permission ?? "permission")}`);
  return out;
}
