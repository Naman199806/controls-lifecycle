"use client";
/** The tabs of a merged page (brief 231, ./merged-pages). */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cx } from "@/components/ui/primitives";
import { mergedTabs, type Merged } from "./merged-pages";
import { useShell } from "./shell-state";
import { usePendingCount } from "./use-pending-count";

export function MergedPageTabs() {
  const pathname = usePathname() ?? "/";
  const { lastLine } = useShell();
  const merged = mergedTabs(pathname, lastLine);
  return merged ? <Tabs merged={merged} pathname={pathname} /> : null;
}

/** Its own component so only merged pages ask for the pending count. */
function Tabs({ merged, pathname }: { merged: Merged; pathname: string }) {
  const { count, more } = usePendingCount(pathname);
  return (
    <nav aria-label={`${merged.name} tabs`} data-merged-tabs className="mx-auto mb-4 flex w-full max-w-[1400px] gap-1 border-b border-line">
      {merged.tabs.map((t) => (
        <Link key={t.label} href={t.href} aria-current={t.current ? "page" : undefined}
          className={cx("-mb-px flex h-11 items-center gap-2 border-b-2 px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent md:h-9",
            t.current ? "border-accent font-medium text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
          {t.label}
          {t.badge === "review" && !!count && (
            <span className="rounded-full bg-accent px-1.5 text-xs font-semibold leading-5 text-accent-ink tabular-nums">{count}{more ? "+" : ""}<span className="sr-only"> pending</span></span>
          )}
        </Link>
      ))}
    </nav>
  );
}
