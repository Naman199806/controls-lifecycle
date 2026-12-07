import { cx } from "@/components/ui/primitives";

/** Racklore AI wordmark: a three-slot rack glyph (one slot in signal amber) plus the name. */
export function Wordmark({ tone = "dark", size = "md" }: { tone?: "dark" | "light"; size?: "md" | "lg" }) {
  const big = size === "lg";
  return (
    <span className="inline-flex items-center gap-2">
      <svg viewBox="0 0 20 20" aria-hidden className={cx(big ? "size-7" : "size-5", tone === "light" ? "text-sidebar-ink" : "text-ink-muted")}>
        <rect x="1" y="1" width="18" height="18" rx="3.5" fill="none" stroke="currentColor" strokeOpacity={0.45} strokeWidth={1.5} />
        <rect x="5" y="5" width="2.5" height="10" rx="0.75" fill="currentColor" fillOpacity={0.7} />
        <rect x="8.75" y="5" width="2.5" height="10" rx="0.75" className="fill-accent" />
        <rect x="12.5" y="5" width="2.5" height="10" rx="0.75" fill="currentColor" fillOpacity={0.7} />
      </svg>
      <span className={cx("font-semibold tracking-tight", big ? "text-xl" : "text-[15px]", tone === "light" ? "text-white" : "text-ink")}>
        Racklore<span className={cx("ml-1 font-medium", tone === "light" ? "text-sidebar-ink" : "text-ink-muted")}>AI</span>
      </span>
    </span>
  );
}
