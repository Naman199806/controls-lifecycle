/**
 * Small building blocks the upload, onboarding and capture screens share.
 * Candidates for components/ui (listed under "Promote to components/ui" in the PR).
 */
import type { ReactNode } from "react";
import { cx } from "@/components/ui/primitives";

/** Numbered progress indicator for a short wizard. */
export function Stepper({ steps, current, text }: {
  steps: string[]; current: number;
  /** The words around the steps, when the page is not in English. */
  text?: { nav: string; position: string; done: string; here: string };
}) {
  return (
    <nav aria-label={text?.nav ?? "Progress"}>
      <p className="mb-2 text-xs font-medium text-ink-muted">{text?.position ?? `Step ${current} of ${steps.length}`}</p>
      <ol className="flex items-center gap-2">
        {steps.map((label, i) => {
          const n = i + 1;
          const done = n < current;
          const here = n === current;
          return (
            <li key={label} className={cx("flex min-w-0 items-center gap-2", here ? "flex-none lg:flex-1" : "flex-1")} aria-current={here ? "step" : undefined}>
              <span
                className={cx(
                  "flex size-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums",
                  done && "border-success bg-success-soft text-success",
                  here && "border-accent bg-accent text-accent-ink",
                  !done && !here && "border-line-strong bg-surface text-ink-faint",
                )}
              >
                {done ? <CheckIcon /> : n}
                <span className="sr-only">{done ? ` (${text?.done ?? "done"})` : here ? ` (${text?.here ?? "current"})` : ""}</span>
              </span>
              {/* Below lg only the current step is named, so five fit in either language; the rest keep a screen-reader label. */}
              <span className={cx("truncate text-xs sm:text-sm", here ? "font-semibold text-ink" : "sr-only text-ink-muted lg:not-sr-only")}>{label}</span>
              {n < steps.length && <span aria-hidden className={cx("h-px flex-1", done ? "bg-success" : "bg-line-strong")} />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Inline callout. `ai` is the trust label tone for AI output. */
export function Notice({ tone = "info", title, children, className }:
  { tone?: "info" | "ai" | "neutral"; title?: ReactNode; children?: ReactNode; className?: string }) {
  return (
    <div
      role="status"
      className={cx(
        "rounded-md border px-3 py-2 text-sm",
        tone === "info" && "border-info/30 bg-info-soft text-ink",
        tone === "ai" && "border-accent/40 bg-accent-soft text-ink",
        tone === "neutral" && "border-line bg-surface-sunken text-ink-muted",
        className,
      )}
    >
      {title && <p className="font-semibold text-ink">{title}</p>}
      {children && <div className={title ? "mt-0.5 text-ink-muted" : undefined}>{children}</div>}
    </div>
  );
}

/** The trust label every AI result carries (docs/design-system.md, hard rule). */
export function AiLabel({ label = "AI suggestion · needs review" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded bg-accent-soft px-1.5 py-0.5 text-xs font-semibold text-accent-strong">
      <span aria-hidden className="size-1.5 rounded-full bg-current" />
      {label}
    </span>
  );
}

export function CheckIcon({ className = "size-3.5" }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" className={className}>
      <path d="M3 8.5l3 3 7-7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function UploadIcon({ className = "size-6" }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className={className}>
      <path d="M12 16V4m0 0l-4 4m4-4l4 4M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function CameraIcon({ className = "size-6" }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className={className}>
      <path d="M4 8h3l2-3h6l2 3h3a1 1 0 011 1v10a1 1 0 01-1 1H4a1 1 0 01-1-1V9a1 1 0 011-1z" strokeLinejoin="round" />
      <circle cx="12" cy="13.5" r="3.5" />
    </svg>
  );
}

/** Large, full-width tap target that wraps a hidden file input (40px+ for one-handed use). */
export const BIG_TAP = "flex min-h-14 w-full cursor-pointer items-center justify-center gap-2 rounded-lg border px-4 text-base font-semibold transition-colors focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent";
