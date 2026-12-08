"use client";
/** Phase stepper: discover -> line pilot -> parallel run -> expand -> optional cut-over. Promote to components/ui. */
import { cx } from "@/components/ui/primitives";
import type { PhaseState } from "./center-types";

const DOT: Record<PhaseState["state"], string> = {
  done: "bg-success text-white border-success",
  current: "bg-accent text-accent-ink border-accent",
  next: "bg-surface text-ink border-line-strong",
  later: "bg-surface text-ink-faint border-line",
};
const STATE_LABEL: Record<PhaseState["state"], string> = { done: "done", current: "current", next: "next", later: "later" };

export function PhaseBar({ phases }: { phases: PhaseState[] }) {
  return (
    <ol className="grid grid-cols-1 gap-2 sm:grid-cols-5" aria-label="Migration phases">
      {phases.map((p, i) => (
        <li key={p.key} aria-current={p.state === "current" ? "step" : undefined}
          className={cx("flex items-center gap-2 rounded-md border px-3 py-2",
            p.state === "current" ? "border-accent bg-accent-soft" : "border-line bg-surface")}>
          <span aria-hidden className={cx("grid size-6 shrink-0 place-items-center rounded-full border text-xs font-semibold", DOT[p.state])}>
            {p.state === "done" ? "✓" : i + 1}
          </span>
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium text-ink">{p.label}</span>
            <span className="block text-xs text-ink-muted">{STATE_LABEL[p.state]}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
