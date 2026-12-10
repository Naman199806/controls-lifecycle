"use client";
import { ServerStatusFooter, StaleDataNote } from "@/features/server-status";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import AuthMenu from "@/components/AuthMenu";
import { UnreadAlertsBadge } from "@/features/alerts/unread-badge";
import { focusPhoneBar, useFocus } from "@/features/focus";
import { PersonaProvider, usePersona } from "@/features/personas/persona-provider";
import { CommandPalette } from "@/features/search";
import { SidebarTourButton } from "@/features/tour";
import { VoiceFab } from "@/features/voice/voice-fab";
import { ContextBar, useRouteContext, useTrail } from "./context-bar";
import { Icon } from "./icons";
import { isActive, phoneBar, pendingLabel, type NavItem } from "./nav-items";
import { PersonaMenu } from "./persona-menu";
import { ShellStateProvider, useShell } from "./shell-state";
import { TenantMenu } from "./tenant-menu";
import { usePendingCount } from "./use-pending-count";
import { Wordmark } from "./wordmark";

/**
 * App shell (brief 103). Desktop: a grouped left sidebar (Work, Parts, Data, Admin) that can collapse to
 * icons, and a context bar on top (Plant ▾ › Line ▾ › Machine ▾, plus Search). Phone: a slim top bar, the
 * context bar, and a bottom bar Home · Lines · Incidents · Search · More (More opens the full menu).
 * Ctrl/⌘ K opens search everywhere. Brief 104: the sidebar and phone bar follow the persona (engineer, manager,
 * maintenance; switch it in the sidebar's Workspace menu); search still reaches every page. A page can opt out of the chrome (sign-in) by rendering an element with
 * `data-bare-page`; globals.css hides `[data-shell-chrome]` then.
 */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <ShellStateProvider>
      <PersonaProvider>
        <ShellFrame>{children}</ShellFrame>
      </PersonaProvider>
    </ShellStateProvider>
  );
}

/** On plant, line and machine pages the context bar replaces page-level breadcrumbs (it marks itself). */
const HIDE_PAGE_CRUMBS = 'body:has([data-context-trail]) #main nav[aria-label="Breadcrumb"]{display:none}';

function ShellFrame({ children }: { children: ReactNode }) {
  const { collapsed, drawerOpen, setDrawerOpen } = useShell();
  const closeDrawer = useCallback(() => setDrawerOpen(false), [setDrawerOpen]);

  return (
    <div className="min-h-screen md:flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-pop">
        Skip to content
      </a>

      <aside data-shell-chrome aria-label="Main" className={cx("hidden shrink-0 bg-sidebar transition-[width] md:block", collapsed ? "w-16" : "w-60")}>
        <div className="sticky top-0 h-screen"><SidebarBody collapsed={collapsed} /></div>
      </aside>

      <header data-shell-chrome className="sticky top-0 z-30 flex h-14 items-center gap-1 border-b border-white/5 bg-sidebar px-3 md:hidden">
        <Link href="/" className="rounded-md px-1 py-2 text-sidebar-ink"><Wordmark tone="light" /></Link>
        <Suspense fallback={null}><TopBarReview /></Suspense>
      </header>

      <Drawer open={drawerOpen} onClose={closeDrawer} />

      <div className="flex min-h-[calc(100vh-3.5rem)] min-w-0 flex-1 flex-col md:min-h-screen">
        <style>{HIDE_PAGE_CRUMBS}</style>
        <Suspense fallback={<div data-shell-chrome className="h-12 border-b border-line bg-surface" />}><ContextBar /></Suspense>
        <main id="main" className="mx-auto w-full max-w-[1400px] flex-1 px-4 pb-6 pt-5 md:px-8 md:py-7">
          <StaleDataNote />
          {children}
        </main>
        <ServerStatusFooter className="mb-24 md:mb-0" />
      </div>

      <Suspense fallback={null}><ShellExtras /></Suspense>
    </div>
  );
}

/** Path-aware extras: phone bar, voice button and search (inside Suspense: they read the URL). */
function ShellExtras() {
  const { drawerOpen, setDrawerOpen, searchOpen, setSearchOpen, lastLine } = useShell();
  const { persona } = usePersona();
  const focus = useFocus();
  const pathname = usePathname() ?? "/";
  const ref = useRouteContext();
  const { trail } = useTrail(ref?.kind === "machine" ? ref : null);
  const lineId = ref?.kind === "line" ? ref.id : trail?.line?.id ?? lastLine;
  const onHub = ref?.kind === "line" || ref?.kind === "machine";
  const closeSearch = useCallback(() => setSearchOpen(false), [setSearchOpen]);
  return (
    <>
      <PhoneBar items={focus.enabled ? focusPhoneBar(focus.lineId) : phoneBar(persona)} pathname={pathname} onSearch={() => setSearchOpen(true)} onMore={() => setDrawerOpen(true)} moreOpen={drawerOpen} />
      <VoiceFab lineId={lineId} onHub={onHub} pathname={pathname} />
      <CommandPalette open={searchOpen} onClose={closeSearch}
        context={{ lineId, machineId: ref?.kind === "machine" ? ref.id : null, machineLineId: trail?.line?.id ?? null }} />
    </>
  );
}

/** Lines always opens the line picker (brief 104 addendum, "line first"); the picker skips itself for one line. */
function linesHref(item: NavItem): string {
  return item.href;
}

function SidebarBody({ onNavigate, collapsed = false }: { onNavigate?: () => void; collapsed?: boolean }) {
  const { toggleCollapsed } = useShell();
  return (
    <div className="flex h-full flex-col">
      <div className={cx("flex h-14 shrink-0 items-center text-sidebar-ink", collapsed ? "justify-center px-2" : "px-4")}>
        <Link href="/" onClick={onNavigate} className="rounded-md py-1" aria-label={collapsed ? "Racklore home" : undefined}>
          {collapsed ? <span aria-hidden className="grid size-8 place-items-center rounded-md bg-sidebar-active text-sm font-semibold text-white">R</span> : <Wordmark tone="light" />}
        </Link>
      </div>
      <nav aria-label="Primary" className={cx("flex-1 overflow-y-auto py-2", collapsed ? "px-2" : "px-3")}>
        <Suspense fallback={<NavList pathname={null} pending={null} collapsed={collapsed} />}>
          <ActiveNavList onNavigate={onNavigate} collapsed={collapsed} />
        </Suspense>
      </nav>
      <div className="shrink-0 space-y-3 border-t border-white/5 py-3">
        {!collapsed && <SidebarTourButton onClick={onNavigate} />}
        {!collapsed && <TenantMenu />}
        {!collapsed && <PersonaMenu onNavigate={onNavigate} />}
        {!collapsed && <AuthMenu />}
        {!onNavigate && (
          <div className={collapsed ? "px-2" : "px-3"}>
            <button type="button" onClick={toggleCollapsed} aria-label={collapsed ? "Expand menu" : "Collapse menu"} title={collapsed ? "Expand menu" : "Collapse menu"}
              className={cx("flex h-9 w-full items-center gap-3 rounded-md text-sm text-sidebar-ink/80 hover:bg-sidebar-active/60 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                collapsed ? "justify-center" : "px-3")}>
              <Icon name={collapsed ? "expand" : "collapse"} className="size-4 shrink-0" />
              {!collapsed && <span>Collapse menu</span>}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function ActiveNavList({ onNavigate, collapsed }: { onNavigate?: () => void; collapsed?: boolean }) {
  const pathname = usePathname();
  const { count, more } = usePendingCount(pathname);
  return <NavList pathname={pathname} pending={pendingLabel(count, more)} onNavigate={onNavigate} collapsed={collapsed} />;
}

function NavList({ pathname, pending, onNavigate, collapsed }: { pathname: string | null; pending: string | null; onNavigate?: () => void; collapsed?: boolean }) {
  const { persona } = usePersona();
  const { sidebar } = useFocus();
  // Pilot focus (brief 141): five items, everything else under one More item. Off or unknown: the usual groups.
  const groups = sidebar.mode === "focus" ? [{ label: "Pilot", items: sidebar.items }] : sidebar.groups;
  return (
    <div className="space-y-4" data-nav-persona={persona ?? "loading"} data-nav-focus={sidebar.mode === "focus" ? "on" : "off"}>
      {groups.map((group) => (
        <div key={group.label} role="group" aria-labelledby={`nav-group-${group.label}`}>
          <p id={`nav-group-${group.label}`}
            className={cx("mb-1 text-[11px] font-medium uppercase tracking-wider text-sidebar-ink/60", collapsed ? "sr-only" : "px-3")}>
            {group.label}
          </p>
          {collapsed && <div aria-hidden className="mx-2 mb-1 border-t border-white/10" />}
          <ul className="space-y-0.5">
            {group.items.map((item) => (
              <NavLink key={item.href} item={item} pathname={pathname} pending={pending} onNavigate={onNavigate} collapsed={collapsed} />
            ))}
            {sidebar.mode === "focus" && (
              <MoreItem items={sidebar.more} pathname={pathname} pending={pending} onNavigate={onNavigate} collapsed={collapsed} />
            )}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** Pilot focus: one "More" item that opens the rest of the usual sidebar (open while the page is inside it). */
function MoreItem({ items, pathname, pending, onNavigate, collapsed }: { items: NavItem[]; pathname: string | null; pending: string | null; onNavigate?: () => void; collapsed?: boolean }) {
  const inside = items.some((i) => isActive(i, pathname));
  const [toggled, setToggled] = useState<boolean | null>(null);
  const open = toggled ?? inside;
  return (
    <li>
      <button type="button" onClick={() => setToggled(!open)} aria-expanded={open} aria-controls="nav-more" title={collapsed ? "More" : undefined}
        className={cx(
          "relative flex h-10 w-full items-center gap-3 rounded-md text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          collapsed ? "justify-center px-0" : "px-3",
          inside && !open ? "bg-sidebar-active font-medium text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white",
        )}>
        <Icon name="more" className="size-4 shrink-0 text-sidebar-ink/80" />
        <span className={collapsed ? "sr-only" : "flex-1 truncate text-left"}>More</span>
        {!collapsed && <Icon name="chevron" className={cx("size-3.5 shrink-0 text-sidebar-ink/60 transition-transform", !open && "rotate-180")} />}
      </button>
      {open && (
        <ul id="nav-more" className={cx("mt-0.5 space-y-0.5", !collapsed && "ml-3 border-l border-white/10 pl-2")}>
          {items.map((item) => <NavLink key={item.href} item={item} pathname={pathname} pending={pending} onNavigate={onNavigate} collapsed={collapsed} />)}
        </ul>
      )}
    </li>
  );
}

function NavLink({ item, pathname, pending, onNavigate, collapsed }: { item: NavItem; pathname: string | null; pending: string | null; onNavigate?: () => void; collapsed?: boolean }) {
  const active = isActive(item, pathname);
  return (
    <li>
      <Link href={linesHref(item)} onClick={onNavigate} aria-current={active ? "page" : undefined}
        title={collapsed ? item.label : undefined}
        className={cx(
          "relative flex h-10 items-center gap-3 rounded-md text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          collapsed ? "justify-center px-0" : "px-3",
          active ? "bg-sidebar-active font-medium text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white",
        )}>
        {active && <span aria-hidden className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-accent" />}
        <Icon name={item.icon} className={cx("size-4 shrink-0", active ? "text-accent" : "text-sidebar-ink/80")} />
        <span className={collapsed ? "sr-only" : "flex-1 truncate"}>{item.label}</span>
        {item.badge === "alerts" && !collapsed && <UnreadAlertsBadge />}
        {item.badge === "review" && pending && (
          <span className={cx("rounded-full bg-accent text-[11px] font-semibold leading-5 text-accent-ink tabular-nums",
            collapsed ? "absolute right-0.5 top-0.5 min-w-4 px-1 text-center text-[10px] leading-4" : "px-1.5")}>
            {pending}<span className="sr-only"> pending</span>
          </span>
        )}
      </Link>
    </li>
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

function PhoneBar({ items, pathname, onSearch, onMore, moreOpen }: {
  items: ReturnType<typeof phoneBar>; pathname: string; onSearch: () => void; onMore: () => void; moreOpen: boolean;
}) {
  const BTN = "flex h-16 flex-1 flex-col items-center justify-center gap-1 text-[11px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent";
  return (
    <nav data-shell-chrome aria-label="Phone" className="fixed inset-x-0 bottom-0 z-30 flex border-t border-white/5 bg-sidebar pb-[env(safe-area-inset-bottom)] md:hidden print:hidden">
      {items.map((p) => {
        if (p.href) {
          const href = p.href;
          const on = p.href === "/" ? pathname === "/" : isActive({ href: p.href, label: p.label, icon: p.icon, also: p.href === "/lines" ? ["/plants", "/machines"] : [] }, pathname);
          return (
            <Link key={p.label} href={href} aria-current={on ? "page" : undefined} className={cx(BTN, on ? "text-white" : "text-sidebar-ink/80")}>
              <Icon name={p.icon} className={cx("size-5", on && "text-accent")} />{p.label}
            </Link>
          );
        }
        return (
          <button key={p.label} type="button" onClick={p.action === "search" ? onSearch : onMore}
            aria-expanded={p.action === "more" ? moreOpen : undefined} aria-controls={p.action === "more" ? "nav-drawer" : undefined}
            className={cx(BTN, "text-sidebar-ink/80")}>
            <Icon name={p.icon} className="size-5" />{p.label}
          </button>
        );
      })}
    </nav>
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
