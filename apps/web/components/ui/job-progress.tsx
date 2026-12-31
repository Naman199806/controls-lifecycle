import type { JobState } from "@/lib/types";

const STEPS: { state: JobState; label: string }[] = [
  { state: "queued", label: "Queued" },
  { state: "running", label: "Running" },
  { state: "succeeded", label: "Done" },
];

const STEP = "rounded-full border px-2 py-0.5";

/** Background job progress: queued → running → succeeded, or failed. */
export function JobProgress({ state, className = "", text }: {
  state: JobState | null; className?: string;
  /** The words, when the page is not in English. */
  text?: { label: string; queued: string; running: string; succeeded: string; failed: string };
}) {
  if (!state) return null;
  const failed = state === "failed";
  const at = failed ? -1 : STEPS.findIndex((s) => s.state === state);
  return (
    <ol aria-label={text?.label ?? "Job status"} className={`flex flex-wrap gap-2 text-xs ${className}`}>
      {STEPS.map((s, i) => {
        const cls = i < at || state === "succeeded" ? "border-success/40 bg-success-soft text-success"
          : i === at ? "border-accent bg-accent-soft font-semibold text-accent-strong"
          : "border-line text-ink-faint";
        return (
          <li key={s.state} aria-current={i === at ? "step" : undefined} className={`${STEP} ${cls}`}>
            {text?.[s.state as "queued" | "running" | "succeeded"] ?? s.label}{i === at && state !== "succeeded" ? "…" : ""}
          </li>
        );
      })}
      {failed && <li className={`${STEP} border-danger/40 bg-danger-soft font-semibold text-danger`}>{text?.failed ?? "Failed"}</li>}
    </ol>
  );
}
