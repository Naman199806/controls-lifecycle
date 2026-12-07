/** Trust labels (docs/design-system.md, "Trust labels"). Promote to components/ui. */
import type { ReactNode } from "react";
import { Badge, cx } from "@/components/ui/primitives";
import type { Citation, Verdict } from "@/lib/types";
import { RULE_VERDICT_LABEL, ruleVerdictKey, type RuleVerdictKey } from "./rule-verdict";

const VERDICT_CLS: Record<RuleVerdictKey, string> = {
  compatible: "bg-success-soft text-success border-success/30",
  not_compatible: "bg-danger-soft text-danger border-danger/30",
  needs_review: "bg-status-eol-soft text-status-eol border-status-eol/30",
};
const VERDICT_ICON: Record<RuleVerdictKey, string> = { compatible: "✓", not_compatible: "✕", needs_review: "!" };

/** "Rule verdict: Compatible / Not compatible / Needs review". Unknown and missing are Needs review. */
export function RuleVerdictBadge({ verdict }: { verdict: Pick<Verdict, "result" | "citations"> | null | undefined }) {
  const k = ruleVerdictKey(verdict);
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-semibold", VERDICT_CLS[k])}>
      <span aria-hidden className="font-mono">{VERDICT_ICON[k]}</span>
      <span><span className="font-medium opacity-80">Rule verdict:</span> {RULE_VERDICT_LABEL[k]}</span>
    </span>
  );
}

/** Cited rules with their source link. */
export function CitationList({ citations }: { citations: Citation[] | null | undefined }) {
  if (!citations?.length) {
    return <p className="text-xs text-ink-muted">No rule cited. Treat this as needs review.</p>;
  }
  return (
    <ul className="grid gap-1 text-xs">
      {citations.map((c) => (
        <li key={c.rule_id} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span className="font-mono text-ink">{c.rule_id}</span>
          {c.source_url ? (
            <a className="text-info underline underline-offset-2 hover:text-ink" href={c.source_url} target="_blank" rel="noreferrer">
              {c.source_note || c.source_url}
            </a>
          ) : <span className="text-ink-muted">{c.source_note}</span>}
          {c.synthetic && <Badge>Synthetic</Badge>}
        </li>
      ))}
    </ul>
  );
}

/** Label for anything written by AI. It proposes and explains; it never decides. */
export function AiLabel({ confidence, children }: { confidence?: number | null; children?: ReactNode }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 text-xs">
      <span className="inline-flex items-center gap-1 rounded border border-dashed border-info/50 bg-info-soft px-1.5 py-0.5 font-medium text-info">
        <span aria-hidden>◇</span> AI suggestion · needs review
      </span>
      {confidence != null && <span className="tabular-nums text-ink-muted">Confidence {Math.round(confidence * 100)}%</span>}
      {children}
    </span>
  );
}

/** Container for AI text: dashed border so it never reads like a confirmed fact. */
export function AiBlock({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cx("rounded-md border border-dashed border-info/40 bg-surface px-3 py-2", className)}>{children}</div>;
}
