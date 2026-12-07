import type { JobState } from "@/lib/types";

const STEPS: { state: JobState; label: string }[] = [
  { state: "queued", label: "Queued" },
  { state: "running", label: "Running" },
  { state: "succeeded", label: "Done" },
];

/** Background job progress: queued → running → succeeded, or failed. */
export function JobProgress({ state, className = "" }: { state: JobState | null; className?: string }) {
  if (!state) return null;
  const failed = state === "failed";
  const at = failed ? -1 : STEPS.findIndex((s) => s.state === state);
  return (
    <ol aria-label="Job status" className={`flex gap-2 text-xs ${className}`}>
      {STEPS.map((s, i) => {
        const cls = i < at || state === "succeeded" ? "border-green-700 text-green-800"
          : i === at ? "border-slate-700 font-semibold text-slate-900"
          : "border-slate-300 text-slate-400";
        return (
          <li key={s.state} aria-current={i === at ? "step" : undefined} className={`border px-2 py-0.5 ${cls}`}>
            {s.label}{i === at && state !== "succeeded" ? "…" : ""}
          </li>
        );
      })}
      {failed && <li className="border border-red-700 px-2 py-0.5 font-semibold text-red-800">Failed</li>}
    </ol>
  );
}
