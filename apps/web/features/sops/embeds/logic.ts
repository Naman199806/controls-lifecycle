/** SOP embeds, pure (brief 108): which SOP a fault opens, and how a machine's SOPs are listed. Unit-tested. */
import type { SopMatch } from "../types";

const key = (code: string | null | undefined) => (code ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "").replace(/(?<!\d)0+(?=\d)/g, "");

/** The approved SOP written for this fault code (punctuation and leading zeros ignored), or null. */
export function faultSop(matches: SopMatch[], faultCode: string | null | undefined): SopMatch | null {
  const want = key(faultCode);
  if (!want) return null;
  return matches.find((m) => m.fault_code != null && key(m.fault_code) === want) ?? null;
}

/** "Start SOP: Clear the infeed jam" (title cut at 60 characters). */
export function startLabel(m: SopMatch): string {
  const t = m.title.length > 60 ? `${m.title.slice(0, 59)}…` : m.title;
  return `Start ${m.kind === "opl" ? "one-point lesson" : "SOP"}: ${t}`;
}

/** A machine's SOPs: written for a fault code first (by code), then the general ones, each by title. */
export function machineSopRows(matches: SopMatch[]): SopMatch[] {
  return [...matches].sort((a, b) => {
    const fa = a.fault_code ? 0 : 1, fb = b.fault_code ? 0 : 1;
    if (fa !== fb) return fa - fb;
    if (a.fault_code && b.fault_code && a.fault_code !== b.fault_code) return a.fault_code.localeCompare(b.fault_code);
    return a.title.localeCompare(b.title);
  });
}
