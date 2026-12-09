/** A readable line diff: removed lines struck through on red, added lines on green, both with a +/\u2212 sign and a
 *  screen-reader word, so colour is never the only cue. Promoted from features/line-hub/shared.tsx (brief 132). */
import { diffOpSign, diffOpSpeech, type DiffLine } from "./diff-view-logic";

export type { DiffLine };

export function DiffView({ diff, label }: { diff: DiffLine[]; label: string }) {
  if (!diff.length) return <p className="px-4 py-3 text-sm text-ink-muted">No text changes.</p>;
  return (
    <ol aria-label={label} className="overflow-x-auto font-mono text-xs leading-6">
      {diff.map((d, i) => (
        <li key={i} className={d.op === "+" ? "bg-success-soft text-ink" : d.op === "-" ? "bg-danger-soft text-ink-muted line-through" : "text-ink-muted"}>
          <span aria-hidden className="inline-block w-6 select-none text-center">{diffOpSign(d.op)}</span>
          <span className="sr-only">{diffOpSpeech(d.op)}</span>
          <span className="whitespace-pre-wrap">{d.text || " "}</span>
        </li>
      ))}
    </ol>
  );
}
