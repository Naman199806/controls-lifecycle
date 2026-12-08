/** Dashboard "morning view" (brief 90): pure helpers, unit-tested. */
import type { LineLive } from "../../features/live/types";

const enc = encodeURIComponent;

export interface FaultedNow {
  count: number;
  /** The live page of the line with the most faulted machines, focused on its first one. */
  href: string | null;
  hint: string;
}

export function faultedNow(lines: LineLive[]): FaultedNow {
  let count = 0;
  let worst: { live: LineLive; faulted: number } | null = null;
  for (const live of lines) {
    const faulted = live.machines.filter((m) => m.state === "faulted").length;
    count += faulted;
    if (faulted > 0 && (!worst || faulted > worst.faulted)) worst = { live, faulted };
  }
  if (!worst) {
    const first = lines[0];
    return {
      count: 0,
      href: first ? `/lines/${enc(first.line.id)}/live` : null,
      hint: lines.length ? `Nothing faulted on ${lines.length} line${lines.length === 1 ? "" : "s"}` : "No lines yet",
    };
  }
  const m = worst.live.machines.find((x) => x.state === "faulted")!;
  const reason = m.reason_text ?? m.reason_code;
  return {
    count,
    href: `/lines/${enc(worst.live.line.id)}/live?machine=${enc(m.id)}`,
    hint: `${m.name}${reason ? `: ${reason}` : ""} · ${worst.live.line.name}`,
  };
}

/** Open action items come from incident timelines (brief 88); null while that service is not connected. */
export function actionItemsText(n: number | null): string {
  return n == null ? "—" : String(n);
}
