import type { Device } from "./types";

const COLS: [string, (d: Device) => unknown][] = [
  ["name", (d) => d.name],
  ["catalog_number", (d) => d.catalog_number],
  ["series", (d) => d.series],
  ["vendor", (d) => d.vendor],
  ["firmware", (d) => d.firmware],
  ["parent", (d) => d.parent],
  ["slot", (d) => d.slot],
  ["address", (d) => d.address],
  ["inhibited", (d) => d.inhibited],
];

function cell(v: unknown): string {
  let s = v == null ? "" : String(v);
  // Neutralise spreadsheet formula injection from untrusted file contents.
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function devicesToCsv(devices: Device[]): string {
  const rows = [COLS.map(([h]) => h).join(",")];
  for (const d of devices) rows.push(COLS.map(([, f]) => cell(f(d))).join(","));
  return rows.join("\r\n") + "\r\n";
}
