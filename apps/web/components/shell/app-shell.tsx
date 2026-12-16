"use client";
import { ServerStatusFooter, StaleDataNote } from "@/features/server-status";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import AuthMenu from "@/components/AuthMenu";
import { useUnreadAlerts } from "@/features/alerts/unread-badge";
import { focusPhoneBar, useFocus } from "@/features/focus";
import { PersonaProvider, usePersona } from "@/features/personas/persona-provider";
import { CommandPalette, ShortcutsHost } from "@/features/search";
import { InboxBell } from "@/features/notifications/inbox-bell";
import { SidebarTourButton } from "@/features/tour";
import { VoiceFab } from "@/features/voice/voice-fab";
import { ContextBar, useRouteContext, useTrail } from "./context-bar";
import { Icon } from "./icons";
import { activeKey, canOpen, navKey, sidebarModel } from "@/features/sidebar-prefs/logic";
import { PAGES } from "@/features/sidebar-prefs/pages";
import { SidebarPrefsProvider, useSidebar } from "@/features/sidebar-prefs/provider";
import { CustomizePanel, hiddenNote, overflowNote } from "./customize-panel";
import { focusKeep, isActive, NAV_SECTIONS, phoneBar, pendingLabel, type BadgeCounts } from "./nav-items";
import { NewTicketButton, NewTicketShortcut } from "./new-ticket-button";
import { NavSearch, NavSearchResults } from "./nav-search";
import { NavLink, NavSectionBlock, RailSection, useSectionState, type MoreSection } from "./nav-section";
import { PersonaMenu } from "./persona-menu";
import { RoleBanner } from "./role-banner";
import { ShellStateProvider, useShell } from "./shell-state";
import { TenantMenu } from "./tenant-menu";
import { usePendingCount } from "./use-pending-count";
import { Wordmark } from "./wordmark";

/**
 * App shell (brief 103). Desktop: a left sidebar that can collapse to icons (brief 162: Home, then Plant,
 * Maintenance, Improve, Parts, Data and Admin sections that fold open, a "Go to…" box on top, and in the icon
 * rail one flyout per section), and a context bar on top (Plant ▾ › Line ▾ › Machine ▾, plus Search). Phone: a slim top bar, the
 * context bar, and a bottom bar Home · Lines · Incidents · Search · More (More opens the full menu).
 * Ctrl/⌘ K opens search everywhere. Brief 104: the sidebar and phone bar follow the persona (engineer, manager,
 * maintenance; switch it in the sidebar's Workspace menu); search still reaches every page. A page can opt out of the chrome (sign-in) by rendering an element with
 * `data-bare-page`; globals.css hides `[data-shell-chrome]` then.
 */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <ShellStateProvider>
      <PersonaProvider>
        <SidebarPrefsProvider>
          <ShellFrame>{children}</ShellFrame>
        </SidebarPrefsProvider>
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
        <div className="ml-auto flex items-center gap-1"><NewTicketButton className="h-10" /><InboxBell /><Suspense fallback={null}><TopBarReview /></Suspense></div>
      </header>

      <Drawer open={drawerOpen} onClose={closeDrawer} />

      <div className="flex min-h-[calc(100vh-3.5rem)] min-w-0 flex-1 flex-col md:min-h-screen">
        <style>{HIDE_PAGE_CRUMBS}</style>
        <Suspense fallback={<div data-shell-chrome className="h-12 border-b border-line bg-surface" />}><ContextBar /></Suspense>
        <main id="main" className="mx-auto w-full max-w-[1400px] flex-1 px-4 pb-6 pt-5 md:px-8 md:py-7">
          <StaleDataNote />
          <Suspense fallback={null}><RoleBanner /></Suspense>
          {children}
        </main>
        <ServerStatusFooter className="mb-24 md:mb-0" />
      </div>

      <Suspense fallback={null}><ShellExtras /></Suspense>
      <CustomizePanel />
    </div>
  );
}

/** Path-aware extras: phone bar, voice button and search (inside Suspense: they read the URL). */
function ShellExtras() {
  const { drawerOpen, setDrawerOpen, searchOpen, setSearchOpen, searchSeed, lastLine } = useShell();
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
      <ShortcutsHost lineId={lineId} />
      <NewTicketShortcut />
      <CommandPalette open={searchOpen} onClose={closeSearch} seed={searchSeed}
        context={{ lineId, machineId: ref?.kind === "machine" ? ref.id : null, machineLineId: trail?.line?.id ?? null }} />
    </>
  );
}

function SidebarBody({ onNavigate, collapsed = false }: { onNavigate?: () => void; collapsed?: boolean }) {
  const { toggleCollapsed } = useShell();
  return (
    <div className="relative flex h-full flex-col">
      <div className={cx("flex h-14 shrink-0 items-center text-sidebar-ink", collapsed ? "justify-center px-2" : "px-4")}>
        <Link href="/" onClick={onNavigate} className="rounded-md py-1" aria-label={collapsed ? "Racklore home" : undefined}>
          {collapsed ? <span aria-hidden className="grid size-8 place-items-center rounded-md bg-sidebar-active text-sm font-semibold text-white">R</span> : <Wordmark tone="light" />}
        </Link>
      </div>
      <nav aria-label="Primary" className={cx("flex-1 overflow-y-auto pb-2", collapsed ? "px-2 pt-2" : "pt-0")}>
        <Suspense fallback={<NavList pathname={null} review={{ count: null }} collapsed={collapsed} onNavigate={onNavigate} />}>
          <ActiveNavList onNavigate={onNavigate} collapsed={collapsed} />
        </Suspense>
      </nav>
      {/* After the nav in tab order (brief 162 focus order); drawn top right, or above the collapse button on the rail. */}
      {!onNavigate && !collapsed && <InboxBell className="absolute right-3 top-2" />}
      <div className="shrink-0 space-y-3 border-t border-white/5 py-3">
        <CustomizeButton collapsed={collapsed} onNavigate={onNavigate} />
        {!onNavigate && collapsed && <div className="flex justify-center"><InboxBell /></div>}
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
  return <NavList pathname={pathname} review={{ count, more }} onNavigate={onNavigate} collapsed={collapsed} />;
}

const lineInPath = (pathname: string | null) => {
  const m = /^\/lines\/([^/?#]+)/.exec(pathname ?? "");
  return m ? decodeURIComponent(m[1]) : null;
};

/**
 * Brief 221: the person's pins on top (Home first, then their own headings), every other page they can open under one
 * "More tools" fold. Pilot focus (brief 141): the five instead of the pins, and More tools keeps only what focus keeps.
 */
function NavList({ pathname, review, onNavigate, collapsed }: {
  pathname: string | null; review: BadgeCounts["review"]; onNavigate?: () => void; collapsed?: boolean;
}) {
  const { persona, homeLineId } = usePersona();
  const { lastLine, openSearch } = useShell();
  const { sidebar } = useFocus();
  const { view, ctx, ready } = useSidebar();
  const alerts = useUnreadAlerts();
  const badges: BadgeCounts = { review, alerts };
  const lineId = lineInPath(pathname) ?? lastLine ?? homeLineId;
  const focusOn = sidebar.mode === "focus";
  const model = sidebarModel(view, ctx);
  const top = focusOn ? sidebar.items : model.pins;
  const keep = focusOn ? focusKeep(sidebar.items, sidebar.more) : null;
  const rest = keep ? PAGES.filter((p) => p.key !== "home" && canOpen(p.key, ctx.admin) && keep(p.item)).map((p) => p.item) : model.more;
  const groups = NAV_SECTIONS.map((s) => ({ label: s.label, items: s.items.filter((i) => rest.some((r) => r.key === i.key)) })).filter((g) => g.items.length > 0);
  const more: MoreSection = { key: "more", label: "More tools", icon: "more", items: groups.flatMap((g) => g.items), groups };
  const all = [...top, ...more.items];
  const on = activeKey(pathname, all);
  const current = more.items.some((i) => navKey(i) === on) ? "more" : null;
  const { isOpen, toggle } = useSectionState(current, pathname, !!onNavigate);
  const [query, setQuery] = useState("");
  const [fly, setFly] = useState<{ path: string | null } | null>(null);
  const flyOpen = !!fly && fly.path === pathname;     // a flyout closes when the page changes
  const closeFly = useCallback(() => setFly(null), []);
  const listId = useId();
  const link = { activeKey: on, badges, lineId, onNavigate, collapsed };
  const headed = focusOn ? [] : view.groups.filter((g) => model.pins.some((p) => p.group === g));
  const plain = focusOn ? sidebar.items : model.pins.filter((p) => !p.group);

  return (
    <div data-nav-persona={persona ?? "loading"} data-nav-focus={focusOn ? "on" : "off"} data-nav-ready={ready ? "true" : "false"}>
      {!collapsed && <NavSearch query={query} onQuery={setQuery} items={all} lineId={lineId} onNavigate={onNavigate} shortcut={!onNavigate} listId={listId} />}
      {query && !collapsed ? (
        <div className="px-3">
          <NavSearchResults id={listId} query={query} items={all}
            onSearchAll={(q) => { setQuery(""); onNavigate?.(); openSearch(q); }}
            render={(item) => <NavLink key={navKey(item)} item={item} {...link} onNavigate={() => { setQuery(""); onNavigate?.(); }} />} />
        </div>
      ) : (
        <div className={cx("space-y-1", !collapsed && "px-3")}>
          <ul className="space-y-0.5" data-nav-pins role={focusOn ? "group" : undefined} aria-label={focusOn ? "Pilot" : "Pinned"}>
            {plain.map((item) => <NavLink key={navKey(item)} item={item} {...link} />)}
          </ul>
          {headed.map((g) => (
            <div key={g} role="group" aria-label={g} data-nav-group={g}>
              <p aria-hidden className={collapsed ? "mx-2 my-1 border-t border-white/10" : "px-3 pb-0.5 pt-2 text-xs font-semibold text-sidebar-ink/70"}>{collapsed ? null : g}</p>
              <ul className="space-y-0.5">{model.pins.filter((p) => p.group === g).map((item) => <NavLink key={navKey(item)} item={item} {...link} />)}</ul>
            </div>
          ))}
          {!focusOn && !collapsed && (view.hidden > 0 || view.overflow > 0) && (
            <p data-nav-note className="px-3 py-1 text-xs text-sidebar-ink/70">{view.hidden > 0 ? hiddenNote(view.hidden) : overflowNote(view.overflow)}</p>
          )}
          {more.items.length > 0 && (collapsed ? (
            <ul className="space-y-0.5 border-t border-white/10 pt-1" aria-label="Sections">
              <RailSection section={more} current={current === "more"} open={flyOpen} onOpen={() => setFly({ path: pathname })} onClose={closeFly} {...link} />
            </ul>
          ) : <NavSectionBlock section={more} open={isOpen("more")} onToggle={() => toggle("more")} current={current === "more"} {...link} />)}
        </div>
      )}
    </div>
  );
}

/** "Customize sidebar", at the bottom of the sidebar (brief 221). Pilot focus sets its own menu, so it hides there. */
function CustomizeButton({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const { setPanelOpen } = useSidebar();
  const { sidebar } = useFocus();
  if (sidebar.mode === "focus") return null;
  return (
    <div className={collapsed ? "px-2" : "px-3"}>
      <button type="button" aria-label={collapsed ? "Customize sidebar" : undefined} title={collapsed ? "Customize sidebar" : undefined}
        onClick={() => { onNavigate?.(); setPanelOpen(true); }}
        className={cx("flex h-11 w-full items-center gap-3 rounded-md text-sm text-sidebar-ink/80 hover:bg-sidebar-active/60 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          collapsed ? "justify-center" : "px-3")}>
        <Icon name="settings" className="size-4 shrink-0" />
        {!collapsed && <span>Customize sidebar</span>}
      </button>
    </div>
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
      <span className="rounded-full bg-accent px-1.5 text-xs font-semibold leading-5 text-accent-ink tabular-nums">{label}</span>
      <span className="sr-only">pending reviews</span>
    </Link>
  );
}

function PhoneBar({ items, pathname, onSearch, onMore, moreOpen }: {
  items: ReturnType<typeof phoneBar>; pathname: string; onSearch: () => void; onMore: () => void; moreOpen: boolean;
}) {
  const BTN = "flex h-16 flex-1 flex-col items-center justify-center gap-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent";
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
