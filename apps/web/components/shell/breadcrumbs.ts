/**
 * Breadcrumb tab crumb (brief 175): the context bar shows Plant › Line › Machine; below the hub it adds the tab or
 * page you are on ("Parts and spares", "Ask / fault code", "Shift report"). Pure: unit-tested in breadcrumbs.test.ts.
 */
import { lineDestinations } from "../../features/lines/tabs";
import { machineDestinations } from "../../features/machines/tabs";

const path = (p: string) => p.split(/[?#]/)[0].replace(/\/+$/, "");

/** The page label under a line or machine hub, or null on the hub itself or a page the maps do not know. */
export function tabCrumb(kind: "line" | "machine", id: string, pathname: string, lineId?: string | null): string | null {
  const here = path(pathname);
  const dests = kind === "line" ? lineDestinations(id) : machineDestinations(id, lineId);
  const root = kind === "line" ? `/lines/${encodeURIComponent(id)}` : `/machines/${encodeURIComponent(id)}`;
  if (here === root || here === decodeURIComponent(root)) return null;
  let best: { label: string; len: number } | null = null;
  for (const d of dests) {
    const h = path(d.href);
    if (h === root || h === decodeURIComponent(root)) continue;
    const match = here === h || here === decodeURIComponent(h) || here.startsWith(h + "/") || here.startsWith(decodeURIComponent(h) + "/");
    if (match && (!best || h.length > best.len)) best = { label: d.label, len: h.length };
  }
  return best?.label ?? null;
}
