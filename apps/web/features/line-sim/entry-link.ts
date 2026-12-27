/** The way into "try a change" from somewhere a problem is seen. No catalog here: it sits on the line map. */
export function tryHref(lineId: string, machineId?: string | null, reason?: string | null): string {
  const q = new URLSearchParams();
  if (machineId) q.set("machine", machineId);
  if (reason) q.set("reason", reason);
  const s = q.toString();
  return `/lines/${encodeURIComponent(lineId)}/simulate${s ? `?${s}` : ""}`;
}
export const WHAT_IF_TEXT = { en: "What if this stopped less?", es: "¿Y si se detuviera menos?" } as const;
