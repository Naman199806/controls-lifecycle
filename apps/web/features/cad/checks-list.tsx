"use client";
import { useState } from "react";
import { Badge } from "@/components/ui/primitives";
import type { Check } from "./types";

function fmt(v: number | null, unit: string): string {
  if (v == null) return "";
  return `${Number.isInteger(v) ? v : v.toFixed(2)}${unit ? ` ${unit === "deg" ? "°" : unit}` : ""}`;
}

function Row({ c }: { c: Check }) {
  const fail = c.status === "fail";
  return (
    <li className="flex gap-3 border-b border-line px-4 py-2.5 last:border-b-0">
      <span className="mt-0.5 shrink-0">
        <Badge tone={fail ? "danger" : "success"}>{fail ? "Fail" : "Pass"}</Badge>
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm text-ink">
          <span className="font-medium">{c.subject}</span>
          <span className="text-ink-muted"> · {c.title}</span>
        </p>
        <p className={fail ? "text-sm text-danger" : "text-xs text-ink-muted"}>{c.message}
          {c.required != null && fail && <span className="text-ink-muted"> (needs {fmt(c.required, c.unit)})</span>}
        </p>
        <p className="mt-0.5 text-xs text-ink-faint">
          <span className="font-mono">{c.rule_id}</span> · Source: {c.source}
        </p>
      </div>
    </li>
  );
}

/** DFM checks: failures first and always open; passes folded behind a toggle. Every row names rule and source. */
export function ChecksList({ checks, stale }: { checks: Check[]; stale?: boolean }) {
  const [showPassed, setShowPassed] = useState(false);
  const fails = checks.filter((c) => c.status === "fail");
  const passes = checks.filter((c) => c.status === "pass");
  return (
    <div className={stale ? "opacity-60" : undefined} aria-busy={stale || undefined}>
      {fails.length > 0 && <ul className="border-b border-line">{fails.map((c, i) => <Row key={`f${i}`} c={c} />)}</ul>}
      {passes.length > 0 && (
        <div className="px-4 py-2">
          <button type="button" className="text-sm font-medium text-ink-muted underline underline-offset-2 hover:text-ink"
            aria-expanded={showPassed} onClick={() => setShowPassed((v) => !v)}>
            {showPassed ? "Hide" : "Show"} {passes.length} passed check{passes.length === 1 ? "" : "s"}
          </button>
        </div>
      )}
      {showPassed && <ul className="border-t border-line">{passes.map((c, i) => <Row key={`p${i}`} c={c} />)}</ul>}
    </div>
  );
}
