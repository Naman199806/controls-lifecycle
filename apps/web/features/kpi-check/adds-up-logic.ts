/** The words of "does it add up" (brief 379): the answer and one sentence for each thing between the two numbers. */
import type { Translate } from "@/lib/i18n/locale";
import type { AddsUp, AddsUpReason } from "./live-types";

const signed = (n: number) => (n > 0 ? `+${n}` : String(n));

export function verdict(t: Translate, got: AddsUp): string {
  if (got.status === "cannot_say") return t(`kpilive.adds_cannot_${got.cannot_say ?? "no_reading"}`);
  return t(`kpilive.adds_${got.status}`, { parts: got.parts ?? 0, difference: got.difference ?? 0, machine: got.machine_name });
}

export function reasonText(t: Translate, r: AddsUpReason, time: (iso: string) => string): string {
  return t(`kpilive.adds_why_${r.kind}`, {
    from: r.start ? time(r.start) : "", to: r.end ? time(r.end) : "",
    before: r.before ?? 0, after: r.after ?? 0, parts: signed(r.parts),
  });
}
