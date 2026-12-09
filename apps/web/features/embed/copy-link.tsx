"use client";
/** "Copy Racklore link": a tech pastes the machine (and fault) link into a work order themselves. Racklore never
 *  writes into the CMMS. Place it on each machine and fault (integration note for app/machines/[id]/page.tsx). */
import { useState } from "react";
import { cx } from "@/components/ui/primitives";
import { rackloreLink } from "./logic";

export function CopyRackloreLink({ machineId, faultCode, origin, className, compact }: {
  machineId: string; faultCode?: string | null; origin?: string; className?: string; compact?: boolean;
}) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const [shown, setShown] = useState<string | null>(null);
  async function copy() {
    const base = origin ?? (typeof window !== "undefined" ? window.location.origin : "");
    const link = rackloreLink(base, machineId, faultCode);
    try {
      await navigator.clipboard.writeText(link);
      setState("copied");
      setShown(null);
    } catch {
      setState("failed");                       // clipboard blocked (some iframes): show it to select by hand
      setShown(link);
    }
    window.setTimeout(() => setState("idle"), 2500);
  }
  return (
    <span className={cx("inline-flex flex-col gap-1", className)}>
      <button type="button" onClick={copy}
        className={cx("inline-flex min-h-10 items-center justify-center gap-1.5 rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
          compact && "min-h-9 px-2 text-xs")}
        aria-label={faultCode ? `Copy Racklore link for fault ${faultCode}` : "Copy Racklore link for this machine"}>
        <svg aria-hidden viewBox="0 0 16 16" className="size-4 fill-none stroke-current stroke-[1.5]"><rect x="5" y="5" width="8" height="9" rx="1.5" /><path d="M3 11V3.5A1.5 1.5 0 0 1 4.5 2H10" /></svg>
        {state === "copied" ? "Link copied" : "Copy Racklore link"}
      </button>
      <span role="status" aria-live="polite" className="text-xs text-ink-muted">
        {state === "copied" ? "Paste it into the work order." : null}
      </span>
      {shown && <input readOnly value={shown} aria-label="Racklore link" onFocus={(e) => e.currentTarget.select()} className="w-full rounded-md border border-line bg-surface-sunken px-2 py-1 font-mono text-xs text-ink" />}
    </span>
  );
}
