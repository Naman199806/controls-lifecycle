"use client";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import type { CheckResult } from "./types";

/** What rules.problem_solving says about the saved report: ready for review or the reasons it is not. */
export function CheckPanel({ check, stale }: { check: CheckResult; stale: string | null }) {
  const blocking = check.issues.filter((i) => i.blocking);
  const warnings = check.issues.filter((i) => !i.blocking);
  return (
    <Card>
      <CardHeader title="Ready for review?"
        subtitle={`Rule check ${check.policy_version}`}
        actions={check.ready ? <Badge tone="success">Ready</Badge> : <Badge tone="danger">{blocking.length} to fix</Badge>} />
      <div className="space-y-3 px-4 py-3 text-sm">
        {stale && <p className="rounded-md bg-info-soft px-2.5 py-1.5 text-xs text-info">{stale}</p>}
        {check.ready && blocking.length === 0 && (
          <p className="text-ink-muted">Every discipline has its required fields, the root cause has evidence, permanent actions have an owner and a due date, and there is a verification step.</p>
        )}
        {blocking.length > 0 && (
          <ul className="space-y-1.5" aria-label="Blocking issues">
            {blocking.map((i, n) => (
              <li key={n} className="flex gap-2">
                <span aria-hidden className="mt-1.5 size-1.5 shrink-0 rounded-full bg-danger" />
                <span>{i.message}</span>
              </li>
            ))}
          </ul>
        )}
        {warnings.length > 0 && (
          <ul className="space-y-1.5 text-ink-muted" aria-label="Warnings">
            {warnings.map((i, n) => (
              <li key={n} className="flex gap-2">
                <span aria-hidden className="mt-1.5 size-1.5 shrink-0 rounded-full bg-accent" />
                <span>{i.message}</span>
              </li>
            ))}
          </ul>
        )}
        <details className="text-xs text-ink-faint">
          <summary className="cursor-pointer select-none">Method sources</summary>
          <p className="mt-1">{check.source}</p>
        </details>
      </div>
    </Card>
  );
}
