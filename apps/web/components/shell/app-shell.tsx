"use client";
import { ServerStatusFooter, StaleDataNote } from "@/features/server-status";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useCallback, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type ComponentType, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import AuthMenu from "@/components/AuthMenu";
import { useUnreadAlerts } from "@/features/alerts/unread-badge";
import { focusPhoneBar, useFocus } from "@/features/focus";
import { API_CONFIGURED } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { isFramelessPath, isPublicPath } from "@/lib/auth/paths";
import { useTenant } from "@/features/tenants/tenant-provider";
import { isBare, subscribeBare } from "./bare-mark";
import { FrameData } from "./frame-data";
import { navLabel } from "@/lib/i18n/nav-label";
import { useShellT } from "@/lib/i18n/shell";
import { PersonaProvider, usePersona } from "@/features/personas/persona-provider";
import dynamic from "next/dynamic";
import { ShortcutsHost } from "@/features/search/shortcuts";
import type { PaletteContext } from "@/features/search/command-palette";
import { InboxBell } from "@/features/notifications/inbox-bell";
import { SidebarTourButton } from "@/features/tour";
import { VoiceFab } from "@/features/voice/voice-fab";
import { openCapture } from "@/features/capture/capture-state";
import { ContextBar, useRouteContext, useTrail } from "./context-bar";
import { Icon } from "./icons";
import { useIsStaff } from "@/features/sidebar-prefs/access";
import { activeKey, allowed, navKey, pinItems } from "@/features/sidebar-prefs/logic";
import { PAGES } from "@/features/sidebar-prefs/pages";
import { buildSections } from "@/features/sidebar-prefs/sections";
import { restSection, startItems } from "@/features/sidebar-prefs/start";
import { SidebarPrefsProvider, useSidebar } from "@/features/sidebar-prefs/provider";
import { hiddenNote, overflowNote } from "./customize-notes";
import { focusKeep, isActive, phoneBar, pendingLabel, type BadgeCounts, type Me } from "./nav-items";
import { MergedPageTabs } from "./page-tabs";
import { NewTicketButton, NewTicketShortcut } from "./new-ticket-button";
import { NavSearch, NavSearchResults } from "./nav-search";
import { AllPages, NavLink, NavSectionBlock, useSectionState } from "./nav-section";
import { PersonaMenu } from "./persona-menu";
import { useRole } from "@/features/roles";
import { ShellStateProvider, useShell } from "./shell-state";
import { TenantMenu } from "./tenant-menu";
import { usePendingCount } from "./use-pending-count";
import { Wordmark } from "./wordmark";
import { RouteFocus } from "./route-focus";

/**
 * App shell (brief 103). Desktop: a left sidebar that can collapse to icons (brief 375: a "Go to…" box, the pins,
 * the role's start entries, and All pages holding the sections that fold; seven entries to start with), and
 * a context bar on top (company › plant › department › line › machine, plus Search). Phone: a slim top bar, the
 * context bar, and a bottom bar Home · Lines · Incidents · Search · More (More opens the full menu).
 * Ctrl/⌘ K opens search everywhere. Brief 104: the sidebar and phone bar follow the persona (engineer, manager,
 * maintenance; switch it in the sidebar's Workspace menu); search still reaches every page. A page can opt out of the chrome (sign-in) by rendering an element with
 * `data-bare-page` with the BarePage mark inside; globals.css hides `[data-shell-chrome]` then.
 */
// Brief 245: loaded on first use, not in the first-load JS. Nothing is on screen until they open, and the wrappers below
// render null until then, so the server never renders them: no `ssr: false` (it makes Next's instant validation bail on every route).
const AccountSettingsSync = dynamic(() => import("@/features/floor-mode/account-sync").then((m) => m.AccountSettingsSync));
const CommandPalette = dynamic(() => import("@/features/search/command-palette").then((m) => m.CommandPalette));
// Brief 384 (bundle budget): both show for few people, and only once the frame's data is in.
const RoleBanner = dynamic(() => import("./role-banner").then((m) => m.RoleBanner));
const NoJobNotice = dynamic(() => import("@/features/personas/no-job-notice").then((m) => m.NoJobNotice));
const CustomizePanel = dynamic(() => import("./customize-panel").then((m) => m.CustomizePanel));
/** Fetched after first paint: nearly every company has AI on, so nobody waits for this banner's code. If the fetch fails
 *  (the connection dropped just then) there is no banner; a lazy component would take the whole shell down instead. */
function LazyAiOffBanner() {
  const [Banner, setBanner] = useState<ComponentType | null>(null);
  useEffect(() => { import("@/features/ai-switch/banner").then((m) => setBanner(() => m.AiOffBanner), () => {}); }, []);
  return Banner ? <Banner /> : null;
}
function LazyCustomizePanel() {
  const { panelOpen } = useSidebar();
  const [seen, setSeen] = useState(false);
  if (panelOpen && !seen) setSeen(true);   // once opened, keep it mounted so it can animate closed
  return seen || panelOpen ? <CustomizePanel /> : null;
}
function LazyPalette(props: { open: boolean; onClose: () => void; seed: string; context: PaletteContext }) {
  return props.open ? <CommandPalette {...props} /> : null;
}

/**
 * Brief 384: what of the frame this page gets. `live` draws it and lets it ask for its data; `waiting` keeps its room
 * while the session and the company are not yet known; `none` is a page without it, or a person with nothing to fill it.
 * The frame stays once drawn: a session that ends mid-work is brief 330's business. Without sign-in it is always live.
 */
type Frame = { state: "live" | "waiting" | "none"; account: boolean };

function useFrame(path: string | null): Frame {
  const { user, ready } = useAuth();
  const { resolved, tenants } = useTenant();
  const bare = useSyncExternalStore(subscribeBare, isBare, () => false);
  const frameless = path !== null && (isFramelessPath(path) || bare);
  const signedOut = ready && !user;
  const noCompany = resolved && tenants?.length === 0;
  const member = ready && !!user && resolved && !noCompany;
  const [was, setWas] = useState(false);
  if (AUTH_ENABLED && path !== null && !frameless && member && !was) setWas(true);
  if (!AUTH_ENABLED) return { state: "live", account: true };
  // The person's floor settings follow them onto the floor pages too; a public page is nobody's.
  const account = signedOut || (member && path !== null && !isPublicPath(path));
  if (frameless) return { state: "none", account };
  if (was) return { state: "live", account };
  return { state: signedOut || noCompany ? "none" : "waiting", account };
}

/** Tells the shell where it is. Separate so usePathname sits inside Suspense. */
function Where({ onChange }: { onChange: (path: string) => void }) {
  const pathname = usePathname() ?? "/";
  // Before any effect of this render asks for anything.
  useLayoutEffect(() => onChange(pathname), [pathname, onChange]);
  return null;
}

export function AppShell({ children }: { children: ReactNode }) {
  const [path, setPath] = useState<string | null>(null);
  const frame = useFrame(path);
  return (
    <FrameData.Provider value={frame.state === "live"}>
      <ShellStateProvider>
        <PersonaProvider>
          <SidebarPrefsProvider>
            {AUTH_ENABLED && <Suspense fallback={null}><Where onChange={setPath} /></Suspense>}
            <ShellFrame frame={frame}>{children}</ShellFrame>
          </SidebarPrefsProvider>
        </PersonaProvider>
      </ShellStateProvider>
    </FrameData.Provider>
  );
}

/** On plant, line and machine pages the context bar replaces page-level breadcrumbs (it marks itself). */
/* A sibling selector, not `body:has(...)`: that one made Chrome restyle every element of a large page while anything on
 * it changed (brief 350: 40 ms of each step of a drag). The context bar is rendered before `#main`. */
const HIDE_PAGE_CRUMBS = '[data-context-trail] ~ #main nav[aria-label="Breadcrumb"]{display:none}';

/** Sign-in is in the server's HTML without the frame: hidden only once the page's own mark was read, the sidebar painted
 *  first and then jumped away (brief 384). */
const HIDE_FRAME = "[data-shell-chrome]{display:none}";
function NoFrameAtSignIn() {
  return usePathname() === "/login" ? <style>{HIDE_FRAME}</style> : null;
}

function ShellFrame({ frame, children }: { frame: Frame; children: ReactNode }) {
  const { collapsed, drawerOpen, setDrawerOpen } = useShell();
  const closeDrawer = useCallback(() => setDrawerOpen(false), [setDrawerOpen]);
  const { t } = useShellT();
  const live = frame.state === "live";
  const room = frame.state !== "none";

  // Every part keeps its place (false when absent), so the page is never remounted as the frame comes and goes.
  return (
    <div className="min-h-screen md:flex">
      <Suspense fallback={null}><NoFrameAtSignIn /></Suspense>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-pop">
        {t("shell.skip")}
      </a>

      {room && <aside data-shell-chrome aria-label={t("shell.main")} className={cx("hidden shrink-0 bg-sidebar transition-[width] md:block", collapsed ? "w-16" : "w-60")}>
        {live && <div className="sticky top-0 h-screen"><SidebarBody collapsed={collapsed} /></div>}
      </aside>}

      {room && <header data-shell-chrome className="sticky top-0 z-30 flex h-14 items-center gap-1 border-b border-white/5 bg-sidebar px-3 md:hidden">
        <Link href="/" className="rounded-md px-1 py-2 text-sidebar-ink"><Wordmark tone="light" /></Link>
        {live && <div className="ml-auto flex items-center gap-1"><NewTicketButton className="h-10" /><InboxBell /><Suspense fallback={null}><TopBarReview /></Suspense></div>}
      </header>}

      {live && <Drawer open={drawerOpen} onClose={closeDrawer} />}

      <div className="flex min-h-[calc(100vh-3.5rem)] min-w-0 flex-1 flex-col md:min-h-screen">
        <style>{HIDE_PAGE_CRUMBS}</style>
        {room && (live
          ? <Suspense fallback={<div data-shell-chrome className="h-12 border-b border-line bg-surface" />}><ContextBar /></Suspense>
          : <div data-shell-chrome className="h-12 border-b border-line bg-surface" />)}
        <main id="main" className="outline-none mx-auto w-full max-w-[1400px] flex-1 px-4 pb-6 pt-5 md:px-8 md:py-7">
          <StaleDataNote />
          {live && <LazyAiOffBanner />}
          {live && <Suspense fallback={null}><RoleBanner /></Suspense>}
          {live && <NoJobNotice />}
          {live && <Suspense fallback={null}><MergedPageTabs /></Suspense>}
          {children}
        </main>
        <ServerStatusFooter className="mb-24 md:mb-0" />
      </div>

      <Suspense fallback={null}><RouteFocus />{live && <ShellExtras />}</Suspense>
      {frame.account && <AccountSettingsSync />}
      {live && <CustomizePanel />}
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
      <LazyPalette open={searchOpen} onClose={closeSearch} seed={searchSeed}
        context={{ lineId, machineId: ref?.kind === "machine" ? ref.id : null, machineLineId: trail?.line?.id ?? null }} />
    </>
  );
}

function SidebarBody({ onNavigate, collapsed = false }: { onNavigate?: () => void; collapsed?: boolean }) {
  const { toggleCollapsed } = useShell();
  const { t } = useShellT();
  return (
    <div className="relative flex h-full flex-col">
      <div className={cx("flex h-14 shrink-0 items-center text-sidebar-ink", collapsed ? "justify-center px-2" : "px-4")}>
        <Link href="/" onClick={onNavigate} className="rounded-md py-1" aria-label={collapsed ? t("shell.home_aria") : undefined}>
          {collapsed ? <span aria-hidden className="grid size-8 place-items-center rounded-md bg-sidebar-active text-sm font-semibold text-white">R</span> : <Wordmark tone="light" />}
        </Link>
      </div>
      <nav aria-label={t("shell.primary")} className={cx("flex-1 overflow-y-auto pb-2", collapsed ? "px-2 pt-2" : "pt-0")}>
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
            <button type="button" onClick={toggleCollapsed} aria-label={t(collapsed ? "shell.expand" : "shell.collapse")} title={t(collapsed ? "shell.expand" : "shell.collapse")}
              className={cx("flex h-9 w-full items-center gap-3 rounded-md text-sm text-sidebar-ink/80 hover:bg-sidebar-active/60 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                collapsed ? "justify-center" : "px-3")}>
              <Icon name={collapsed ? "expand" : "collapse"} className="size-4 shrink-0" />
              {!collapsed && <span>{t("shell.collapse")}</span>}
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
 * Brief 231: the person's pins on top (Home first, then their own headings), then the five fixed sections. Only pages
 * they can open are listed; "Go to…" finds every one of those. Pilot focus (brief 141): the five instead of the pins,
 * and the sections keep only what focus keeps.
 */
function NavList({ pathname, review, onNavigate, collapsed }: {
  pathname: string | null; review: BadgeCounts["review"]; onNavigate?: () => void; collapsed?: boolean;
}) {
  const { t } = useShellT();
  const { persona, homeLineId, admin, profile } = usePersona();
  const { collapsed: railed, toggleCollapsed } = useShell();
  const { lastLine, openSearch } = useShell();
  const { sidebar } = useFocus();
  const { role } = useRole();
  const { view, ctx, ready, position, userId } = useSidebar();
  const alerts = useUnreadAlerts();
  const badges: BadgeCounts = { review, alerts };
  const lineId = lineInPath(pathname) ?? lastLine ?? homeLineId;
  const me: Me = { userId: API_CONFIGURED ? userId : null, departmentId: position.departmentId, departmentKey: position.departmentKey };
  const focusOn = sidebar.mode === "focus";
  const pins = pinItems(view);
  const top = focusOn ? sidebar.items : pins;
  const can = (key: string) => allowed(key, ctx);
  const staff = useIsStaff();
  const keep = focusOn ? focusKeep(sidebar.items, sidebar.more) : null;
  const own = buildSections({ role, department: position.departmentKey, level: position.level }, { can, admin, staff, me });
  // Brief 375: the start entries under the pins; everything else is in the sections, under All pages.
  const operator = profile?.operator_home ?? (profile?.job === "operator" && persona === "maintenance");
  // Shown as soon as the role is known, like the pins: saved pins that arrive later take their places.
  const tasks = focusOn || !role ? [] : startItems({ role, department: position.departmentKey, operator }, can, pins.map(navKey));
  const sections = [...own, restSection(own, can)]
    .map((s) => (keep ? { ...s, items: s.items.filter(keep) } : s)).filter((s) => s.items.length > 0);
  const inside = sections.flatMap((s) => s.items);
  // One entry lights: a pin or a start entry first, else the one under All pages.
  const on = activeKey(pathname, [...top, ...tasks, ...inside]);
  const onTop = [...top, ...tasks].some((i) => navKey(i) === on);
  const current = onTop ? null : sections.find((s) => s.items.some((i) => navKey(i) === on))?.key ?? null;
  // Until the role is known the start entries are not there yet: a page of theirs must not open All pages for a moment.
  const waiting = !focusOn && !role;
  const { isOpen, toggle } = useSectionState(current, pathname, current !== null && !waiting);
  const allOpen = isOpen("all");
  const openAll = () => {
    if (!collapsed) { toggle("all"); return; }
    if (railed) toggleCollapsed();
    if (!allOpen) toggle("all");
  };
  const [query, setQuery] = useState("");
  const listId = useId();
  const link = { activeKey: on, badges, lineId, me, onNavigate, collapsed };
  const sectionLink = { ...link, activeKey: onTop ? null : on };
  const headed = focusOn ? [] : view.groups.filter((g) => pins.some((p) => p.group === g));
  const plain = focusOn ? sidebar.items : pins.filter((p) => !p.group);
  // "Go to…": the pins under their own names, then every other page this person can open.
  const everything = [...top, ...PAGES.filter((p) => can(p.key) && !top.some((t) => navKey(t) === p.key) && (!keep || keep(p.item))).map((p) => p.item)];

  return (
    <div data-nav-persona={persona ?? "loading"} data-nav-focus={focusOn ? "on" : "off"} data-nav-ready={ready ? "true" : "false"}>
      {!collapsed && <NavSearch query={query} onQuery={setQuery} items={everything} lineId={lineId} me={me} onNavigate={onNavigate} shortcut={!onNavigate} listId={listId} />}
      {query && !collapsed ? (
        <div className="px-3">
          <NavSearchResults id={listId} query={query} items={everything}
            onSearchAll={(q) => { setQuery(""); onNavigate?.(); openSearch(q); }}
            render={(item) => <NavLink key={navKey(item)} item={item} {...link} onNavigate={() => { setQuery(""); onNavigate?.(); }} />} />
        </div>
      ) : (
        <div className={cx("space-y-1", !collapsed && "px-3")}>
          <div data-nav-pinned>
            {!collapsed && <p aria-hidden className="px-3 pb-0.5 text-xs font-semibold text-sidebar-ink/70">{t(focusOn ? "shell.pilot" : "shell.pinned")}</p>}
            <ul className="space-y-0.5" data-nav-pins role={focusOn ? "group" : undefined} aria-label={t(focusOn ? "shell.pilot" : "shell.pinned")}>
              {plain.map((item) => <NavLink key={navKey(item)} item={item} {...link} />)}
            </ul>
            {headed.map((g) => (
              <div key={g} role="group" aria-label={g} data-nav-group={g}>
                <p aria-hidden className={collapsed ? "mx-2 my-1 border-t border-white/10" : "px-3 pb-0.5 pt-2 text-xs font-semibold text-sidebar-ink/70"}>{collapsed ? null : g}</p>
                <ul className="space-y-0.5">{pins.filter((p) => p.group === g).map((item) => <NavLink key={navKey(item)} item={item} {...link} />)}</ul>
              </div>
            ))}
          </div>
          {!focusOn && !collapsed && (view.hidden > 0 || view.overflow > 0) && (
            <p data-nav-note className="px-3 py-1 text-xs text-sidebar-ink/70">{view.hidden > 0 ? hiddenNote(view.hidden) : overflowNote(view.overflow)}</p>
          )}
          {waiting && (
            <div aria-hidden data-nav-waiting className="space-y-0.5">
              {[1, 2, 3, 4, 5].map((n) => <div key={n} className="h-10 md:h-9" />)}
            </div>
          )}
          {tasks.length > 0 && (
            <ul data-nav-tasks aria-label={t("shell.tasks")} className={cx("space-y-0.5", collapsed && "border-t border-white/10 pt-1")}>
              {tasks.map((item) => <NavLink key={navKey(item)} item={item} {...link} />)}
            </ul>
          )}
          <AllPages open={allOpen} onToggle={openAll} current={current !== null} items={inside} badges={badges} collapsed={collapsed}>
            {sections.map((s) => <NavSectionBlock key={s.key} section={s} open={isOpen(s.key)} onToggle={() => toggle(s.key)} current={current === s.key} {...sectionLink} />)}
          </AllPages>
        </div>
      )}
    </div>
  );
}

/** "Customize sidebar", at the bottom of the sidebar (brief 221). Pilot focus sets its own menu, so it hides there. */
function CustomizeButton({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const { setPanelOpen } = useSidebar();
  const { sidebar } = useFocus();
  const { t } = useShellT();
  if (sidebar.mode === "focus") return null;
  return (
    <div className={collapsed ? "px-2" : "px-3"}>
      <button type="button" aria-label={collapsed ? t("shell.customize") : undefined} title={collapsed ? t("shell.customize") : undefined}
        onClick={() => { onNavigate?.(); setPanelOpen(true); }}
        className={cx("flex h-11 w-full items-center gap-3 rounded-md text-sm text-sidebar-ink/80 hover:bg-sidebar-active/60 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          collapsed ? "justify-center" : "px-3")}>
        <Icon name="settings" className="size-4 shrink-0" />
        {!collapsed && <span>{t("shell.customize")}</span>}
      </button>
    </div>
  );
}

/** Mobile top bar shortcut to the review queue when something is waiting. */
function TopBarReview() {
  const pathname = usePathname();
  const { count, more } = usePendingCount(pathname);
  const label = pendingLabel(count, more);
  const { t } = useShellT();
  if (!label) return null;
  return (
    <Link href="/review" className="ml-auto flex h-10 items-center gap-1.5 rounded-md px-2 text-sm text-sidebar-ink hover:bg-sidebar-active hover:text-white">
      <Icon name="review" />
      <span className="rounded-full bg-accent px-1.5 text-xs font-semibold leading-5 text-accent-ink tabular-nums">{label}</span>
      <span className="sr-only">{t("shell.pending_reviews")}</span>
    </Link>
  );
}

function PhoneBar({ items, pathname, onSearch, onMore, moreOpen }: {
  items: ReturnType<typeof phoneBar>; pathname: string; onSearch: () => void; onMore: () => void; moreOpen: boolean;
}) {
  const { t } = useShellT();
  const onVoice = pathname === "/voice" || pathname.startsWith("/voice/");
  const BTN = "flex h-16 flex-1 flex-col items-center justify-center gap-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent";
  return (
    <nav data-shell-chrome aria-label={t("shell.phone")} className="fixed inset-x-0 bottom-0 z-30 flex border-t border-white/5 bg-sidebar pb-[env(safe-area-inset-bottom)] md:hidden print:hidden">
      {items.map((p, i) => {
        const capture = i === 2 && !onVoice ? <CaptureTab key="capture" /> : null;
        if (p.href) {
          const href = p.href;
          const on = p.href === "/" ? pathname === "/" : isActive({ href: p.href, label: p.label, icon: p.icon, also: p.href === "/lines" ? ["/plants", "/machines"] : [] }, pathname);
          return [capture, (
            <Link key={p.label} href={href} aria-current={on ? "page" : undefined} className={cx(BTN, on ? "text-white" : "text-sidebar-ink/80")}>
              <Icon name={p.icon} className={cx("size-5", on && "text-accent")} />{navLabel(t, p.label)}
            </Link>
          )];
        }
        return [capture, (
          <button key={p.label} type="button" onClick={p.action === "search" ? onSearch : onMore}
            aria-expanded={p.action === "more" ? moreOpen : undefined} aria-controls={p.action === "more" ? "nav-drawer" : undefined}
            className={cx(BTN, "text-sidebar-ink/80")}>
            <Icon name={p.icon} className="size-5" />{navLabel(t, p.label)}
          </button>
        )];
      })}
    </nav>
  );
}

/** The round capture button (brief 256) sits in the bar (brief 375): floating, it covered text and buttons. */
function CaptureTab() {
  const { t } = useShellT();
  return (
    <div className="flex h-16 flex-1 items-center justify-center">
      <button type="button" onClick={() => openCapture()} aria-label={t("shell.capture")} data-capture-fab
        className="grid size-12 place-items-center rounded-full bg-accent text-accent-ink hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white">
        <svg viewBox="0 0 16 16" aria-hidden className="size-6" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round"><path d="M8 2.5v11M2.5 8h11" /></svg>
      </button>
    </div>
  );
}

function Drawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const closeBtn = useRef<HTMLButtonElement>(null);
  const { t } = useShellT();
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
      <div id="nav-drawer" role="dialog" aria-modal="true" aria-label={t("shell.navigation")} inert={!open}
        className={cx("fixed inset-y-0 left-0 z-50 w-72 max-w-[85vw] bg-sidebar shadow-pop transition-transform duration-200",
          open ? "translate-x-0" : "-translate-x-full")}>
        <button ref={closeBtn} type="button" onClick={onClose} aria-label={t("shell.close_navigation")}
          className="absolute right-2 top-2 grid size-10 place-items-center rounded-md text-sidebar-ink hover:bg-sidebar-active hover:text-white">
          <Icon name="close" className="size-5" />
        </button>
        <SidebarBody onNavigate={onClose} />
      </div>
    </div>
  );
}
