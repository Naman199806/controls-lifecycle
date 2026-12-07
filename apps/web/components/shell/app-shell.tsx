"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import AuthMenu from "@/components/AuthMenu";
import { Icon } from "./icons";
import { isActive, NAV_ITEMS, pendingLabel } from "./nav-items";
import { TenantMenu } from "./tenant-menu";
import { usePendingCount } from "./use-pending-count";
import { UnreadAlertsBadge } from "@/features/alerts/unread-badge";
import { SidebarTourButton } from "@/features/tour";
import { Wordmark } from "./wordmark";

/**
 * Left sidebar app shell. Below `md` it is a top bar with a slide-out drawer.
 * A page can opt out of the chrome (the sign-in screen does) by rendering an element with
 * `data-bare-page`; globals.css hides `[data-shell-chrome]` then, with no pathname check.
 */
export function AppShell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="min-h-screen md:flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-pop">
        Skip to content
      </a>

      <aside data-shell-chrome aria-label="Main" className="hidden w-60 shrink-0 bg-sidebar md:block"><div className="sticky top-0 h-screen">
        <SidebarBody /></div>
      </aside>

      <header data-shell-chrome className="sticky top-0 z-30 flex h-14 items-center gap-1 border-b border-white/5 bg-sidebar px-2 md:hidden">
        <button type="button" onClick={() => setOpen(true)} aria-expanded={open} aria-controls="nav-drawer" aria-label="Open navigation"
          className="grid size-10 place-items-center rounded-md text-sidebar-ink hover:bg-sidebar-active hover:text-white">
          <Icon name="menu" className="size-5" />
        </button>
        <Link href="/" className="rounded-md px-1 py-2 text-sidebar-ink"><Wordmark tone="light" /></Link>
        <Suspense fallback={null}><TopBarReview /></Suspense>
      </header>

      <Drawer open={open} onClose={() => setOpen(false)} />

      <div className="min-w-0 flex-1">
        <main id="main" className="mx-auto w-full max-w-[1400px] px-4 py-5 md:px-8 md:py-7">{children}</main>
      </div>
    </div>
  );
}

function SidebarBody({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 shrink-0 items-center px-4 text-sidebar-ink">
        <Link href="/" onClick={onNavigate} className="rounded-md py-1"><Wordmark tone="light" /></Link>
      </div>
      <nav aria-label="Primary" className="flex-1 overflow-y-auto px-3 py-2">
        <Suspense fallback={<NavList pathname={null} pending={null} />}>
          <ActiveNavList onNavigate={onNavigate} />
        </Suspense>
      </nav>
      <div className="shrink-0 space-y-3 border-t border-white/5 py-3">
        <SidebarTourButton onClick={onNavigate} />
        <TenantMenu />
        <AuthMenu />
      </div>
    </div>
  );
}

function ActiveNavList({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const { count, more } = usePendingCount(pathname);
  return <NavList pathname={pathname} pending={pendingLabel(count, more)} onNavigate={onNavigate} />;
}

function NavList({ pathname, pending, onNavigate }: { pathname: string | null; pending: string | null; onNavigate?: () => void }) {
  return (
    <ul className="space-y-0.5">
      {NAV_ITEMS.map((item) => {
        const active = isActive(item, pathname);
        return (
          <li key={item.href}>
            <Link href={item.href} onClick={onNavigate} aria-current={active ? "page" : undefined}
              className={cx(
                "relative flex h-10 items-center gap-3 rounded-md px-3 text-sm transition-colors md:h-9",
                active ? "bg-sidebar-active font-medium text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white",
              )}>
              {active && <span aria-hidden className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-accent" />}
              <Icon name={item.icon} className={cx("size-4 shrink-0", active ? "text-accent" : "text-sidebar-ink/80")} />
              <span className="flex-1 truncate">{item.label}</span>
              {item.badge === "alerts" && <UnreadAlertsBadge />}
              {item.badge === "review" && pending && (
                <span className="rounded-full bg-accent px-1.5 text-[11px] font-semibold leading-5 text-accent-ink tabular-nums">
                  {pending}<span className="sr-only"> pending</span>
                </span>
              )}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/** Mobile top bar shortcut to the review queue when something is waiting. */
function TopBarReview() {
  const pathname = usePathname();
  const { count, more } = usePendingCount(pathname);
  const label = pendingLabel(count, more);
  if (!label) return null;
  return (
    <Link href="/review" className="ml-auto flex h-10 items-center gap-1.5 rounded-md px-2 text-sm text-sidebar-ink hover:bg-sidebar-active hover:text-white">
      <Icon name="review" />
      <span className="rounded-full bg-accent px-1.5 text-[11px] font-semibold leading-5 text-accent-ink tabular-nums">{label}</span>
      <span className="sr-only">pending reviews</span>
    </Link>
  );
}

function Drawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const closeBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    closeBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); document.body.style.overflow = overflow; };
  }, [open, onClose]);

  return (
    <div data-shell-chrome className="md:hidden">
      <div aria-hidden onClick={onClose}
        className={cx("fixed inset-0 z-40 bg-ink/50 transition-opacity", open ? "opacity-100" : "pointer-events-none opacity-0")} />
      <div id="nav-drawer" role="dialog" aria-modal="true" aria-label="Navigation" inert={!open}
        className={cx("fixed inset-y-0 left-0 z-50 w-72 max-w-[85vw] bg-sidebar shadow-pop transition-transform duration-200",
          open ? "translate-x-0" : "-translate-x-full")}>
        <button ref={closeBtn} type="button" onClick={onClose} aria-label="Close navigation"
          className="absolute right-2 top-2 grid size-10 place-items-center rounded-md text-sidebar-ink hover:bg-sidebar-active hover:text-white">
          <Icon name="close" className="size-5" />
        </button>
        <SidebarBody onNavigate={onClose} />
      </div>
    </div>
  );
}
