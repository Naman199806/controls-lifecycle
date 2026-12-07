/** Paths for the risk report: API download URLs and the in-app print page. Pure, unit-tested. */
import type { ReportFormat, ReportScope } from "./types";

export function isReportScope(s: string): s is ReportScope {
  return s === "plant" || s === "machine";
}

/** API path, e.g. `/plants/p1/report?format=pdf&paper=a4&storeroom_id=s1`. */
export function reportApiPath(scope: ReportScope, id: string, format: ReportFormat | "json",
  opts: { paper?: "a4" | "letter"; storeroomIds?: string[] } = {}): string {
  const qs = new URLSearchParams({ format });
  if (format === "pdf") qs.set("paper", opts.paper ?? "a4");
  for (const s of opts.storeroomIds ?? []) qs.append("storeroom_id", s);
  return `/${scope}s/${encodeURIComponent(id)}/report?${qs}`;
}

/** In-app print page. */
export function reportPagePath(scope: ReportScope, id: string): string {
  return `/reports/${scope}/${encodeURIComponent(id)}`;
}

/** Filename from a Content-Disposition header, falling back to a safe default. */
export function filenameFrom(disposition: string | null, fallback: string): string {
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition ?? "");
  const name = m ? decodeURIComponent(m[1]).trim() : "";
  return /^[\w.-]+$/.test(name) ? name : fallback;
}

/** Paper size from the browser locale: Letter for the US and Canada, A4 elsewhere. */
export function paperFor(locale: string | undefined): "a4" | "letter" {
  return /-(US|CA)\b/i.test(locale ?? "") ? "letter" : "a4";
}
