"use client";
/** The OEM portal's own shell (brief 100): no plant navigation, no company picker. It renders `data-bare-page`
 *  so the plant app shell hides, and covers the viewport with its own top bar. OEM users never see plant pages. */
import { BarePage } from "@/components/shell/bare-page";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, type ReactNode } from "react";
import { Wordmark } from "@/components/shell/wordmark";
import { cx } from "@/components/ui/primitives";

const NAV = [
  { href: "/oem", label: "Overview", match: (p: string) => p === "/oem" },
  { href: "/oem/publications/new", label: "Publish", match: (p: string) => p.startsWith("/oem/publications") },
  { href: "/oem/field-stats", label: "Field data", match: (p: string) => p.startsWith("/oem/field-stats") },
];

function OemNav() {
  const path = (usePathname() ?? "/oem").replace(/\/+$/, "") || "/oem";
  return (
    <nav aria-label="OEM portal" className="-mx-1 flex w-full gap-1 overflow-x-auto md:mx-0 md:ml-auto md:w-auto">
      {NAV.map((n) => {
        const on = n.match(path);
        return (
          <Link key={n.href} href={n.href} aria-current={on ? "page" : undefined}
            className={cx("inline-flex h-10 items-center whitespace-nowrap rounded-md px-3 text-sm",
              on ? "bg-sidebar-active font-medium text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white")}>
            {n.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function OemShell({ children }: { children: ReactNode }) {
  return (
    <div data-bare-page className="fixed inset-0 z-40 overflow-y-auto bg-canvas"><BarePage />
      <a href="#oem-main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-pop">
        Skip to content
      </a>
      <header className="sticky top-0 z-10 border-b border-white/5 bg-sidebar">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 md:h-14 md:flex-nowrap md:py-0">
          <Link href="/oem" className="flex items-center gap-2 rounded-md focus-visible:outline-2 focus-visible:outline-accent">
            <Wordmark tone="light" />
            <span className="whitespace-nowrap rounded bg-sidebar-active px-1.5 py-0.5 text-xs font-medium text-sidebar-ink">OEM portal</span>
          </Link>
          <Suspense fallback={<div className="h-10 w-full md:ml-auto md:w-auto" />}><OemNav /></Suspense>
        </div>
      </header>
      <main id="oem-main" className="mx-auto min-w-0 max-w-[1400px] px-4 py-6"><Suspense fallback={null}>{children}</Suspense></main>
      <footer className="mx-auto max-w-[1400px] px-4 pb-8 text-xs text-ink-faint">
        Plants choose what they share and can stop at any time. You see aggregates over at least 3 plants, never a
        plant name, a person, free text or a document.
      </footer>
    </div>
  );
}
