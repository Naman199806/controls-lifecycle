"use client";
/**
 * Sidebar sections that fold open (brief 162). Pure rules live in ./nav-items (unit-tested in nav-section.test.ts):
 * which section holds the page, persona defaults, the remembered open/shut map and the badge roll-up.
 *
 * - Expanded sidebar: a header button per section (chevron, aria-expanded, aria-controls) over its modules.
 * - Brief 375: the sections sit under All pages; in the collapsed icon rail All pages widens the sidebar.
 * The open/shut map lives in localStorage (`rl.nav.sections`, try/catch) and is read after mount: the server render
 * and the first client render are shut, then the stored map applies with no animation.
 * Brief 231: the sections (Me, My area, Setup, Other pages) are open unless the person shut them.
 */
import Link from "next/link";
import { useIntent } from "@/lib/api/warm";
import { useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import { badgeText } from "@/features/alerts/logic";
import { navLabel } from "@/lib/i18n/nav-label";
import { useShellT } from "@/lib/i18n/shell";
import { navKey } from "@/features/sidebar-prefs/logic";
import { Icon } from "./icons";
import {
  isSectionOpen, moduleHref, parseStoredSections, sectionBadge, SECTIONS_KEY,
  type BadgeCounts, type Me, type NavItem, type NavSection, type SidebarKey, type StoredSections,
} from "./nav-items";

function readStored(): StoredSections | null {
  try { return parseStoredSections(window.localStorage.getItem(SECTIONS_KEY)); } catch { return null; }
}

function writeStored(v: StoredSections) {
  try { window.localStorage.setItem(SECTIONS_KEY, JSON.stringify(v)); } catch { /* blocked storage */ }
}

/** Open/shut state of the sections. Folding the current section by hand lasts until the page changes. */
export function useSectionState(current: SidebarKey | null, pathname: string | null, inAll = false) {
  const [stored, setStored] = useState<StoredSections | null>(null);
  const [foldedHere, setFoldedHere] = useState<{ key: SidebarKey; path: string | null } | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading browser storage after hydration
    setStored(readStored());
  }, []);

  const here = foldedHere && foldedHere.path === pathname ? foldedHere.key : null;
  const isOpen = useCallback((key: SidebarKey) => isSectionOpen(key, { current, stored, foldedHere: here, inAll }), [current, stored, here, inAll]);

  const toggle = useCallback((key: SidebarKey) => {
    const open = !isOpen(key);
    if (key === current || (key === "all" && inAll)) setFoldedHere(open ? null : { key, path: pathname });
    const next = { ...(readStored() ?? stored ?? {}), [key]: open };
    writeStored(next);
    setStored(next);
  }, [isOpen, current, inAll, pathname, stored]);

  return { isOpen, toggle };
}

export interface LinkProps {
  item: NavItem; activeKey: string | null; badges: BadgeCounts; lineId: string | null;
  onNavigate?: () => void; collapsed?: boolean; me?: Me;
}

/** Review: "4" / "50+" pending. Alerts: unread count. */
function itemBadge(item: NavItem, b: BadgeCounts): string | null {
  if (item.badge === "review") return b.review.count ? `${b.review.count}${b.review.more ? "+" : ""}` : null;
  if (item.badge === "alerts") return badgeText(b.alerts ?? 0);
  return null;
}

export function NavLink({ item, activeKey, badges, lineId, onNavigate, collapsed, me }: LinkProps) {
  const active = navKey(item) === activeKey;
  const locked = !!(item as { locked?: boolean }).locked;
  const badge = itemBadge(item, badges);
  const { t } = useShellT();
  const intent = useIntent();   // brief 260: hover or focus loads the page before the click
  return (
    <li>
      <Link href={moduleHref(item, lineId, me)} onClick={onNavigate} {...intent(moduleHref(item, lineId, me))} aria-current={active ? "page" : undefined}
        title={collapsed ? navLabel(t, item.label) : undefined}
        className={cx(
          "relative flex h-10 items-center gap-3 rounded-md text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          collapsed ? "justify-center px-0" : "px-3",
          active ? "bg-sidebar-active font-medium text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white",
        )}>
        {active && <span aria-hidden className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-accent" />}
        <Icon name={item.icon} className={cx("size-4 shrink-0", active ? "text-accent" : "text-sidebar-ink/80")} />
        <span className={collapsed ? "sr-only" : "flex-1 truncate"}>{navLabel(t, item.label)}</span>
        {locked && !collapsed && (
          <span title={t("shell.locked_title")}><Icon name="lock" className="size-3.5 text-sidebar-ink/60" /><span className="sr-only">{t("shell.locked")}</span></span>
        )}
        {badge && (
          <span className={cx("rounded-full bg-accent text-xs font-semibold leading-5 text-accent-ink tabular-nums",
            collapsed ? "absolute right-0.5 top-0.5 min-w-4 px-1 text-center text-xs leading-4" : "px-1.5")}>
            {badge}<span className="sr-only">{" "}{t(item.badge === "review" ? "shell.pending" : "shell.unread")}</span>
          </span>
        )}
      </Link>
    </li>
  );
}

type Section = NavSection<string>;

function SectionLinks({ section, ...link }: Omit<LinkProps, "item"> & { section: Section }) {
  return section.items.map((item) => <NavLink key={navKey(item)} item={item} {...link} />);
}

/** One section in the expanded sidebar: a header button that folds its modules open or shut. */
export function NavSectionBlock({ section, open, onToggle, current, ...link }: Omit<LinkProps, "item" | "collapsed"> & {
  section: Section; open: boolean; onToggle: () => void; current: boolean;
}) {
  const id = useId();
  const { t } = useShellT();
  const rolled = open ? null : sectionBadge(section, link.badges);
  return (
    <div role="group" aria-labelledby={`${id}-h`} data-nav-section={section.key} data-open={open ? "true" : "false"}>
      <button id={`${id}-h`} type="button" onClick={onToggle} aria-expanded={open} aria-controls={`${id}-list`}
        className={cx(
          "flex h-9 w-full items-center gap-2 rounded-md px-3 text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
          current && !open ? "text-white" : "text-sidebar-ink/70 hover:text-white",
        )}>
        <span className="flex-1 text-left">{navLabel(t, section.label)}</span>
        {rolled && (
          <span className="rounded-full bg-accent px-1.5 text-xs font-semibold leading-5 tracking-normal text-accent-ink tabular-nums">
            {rolled}<span className="sr-only">{" "}{t("shell.waiting")}</span>
          </span>
        )}
        <Icon name="chevron" className={cx("size-3.5 shrink-0 text-sidebar-ink/60", !open && "rotate-180")} />
      </button>
      <ul id={`${id}-list`} hidden={!open} className="mb-1 space-y-0.5">
        <SectionLinks section={section} {...link} />
      </ul>
    </div>
  );
}

/**
 * All pages (brief 375): the one door to everything the start menu leaves out. Shut, it shows the badges waiting inside.
 * In the collapsed rail it widens the sidebar and opens. Shut, its dozens of links are not built: they slowed every page.
 */
export function AllPages({ open, onToggle, current, items, badges, collapsed, children }: {
  open: boolean; onToggle: () => void; current: boolean; items: NavItem[]; badges: BadgeCounts; collapsed?: boolean; children?: ReactNode;
}) {
  const id = useId();
  const { t } = useShellT();
  const name = t("shell.all_pages");
  const rolled = open && !collapsed ? null : sectionBadge({ items }, badges);
  return (
    <div data-nav-all data-open={open && !collapsed ? "true" : "false"} className="border-t border-white/10 pt-1">
      <button type="button" onClick={(e) => {
          onToggle();
          // Opening it brings what is inside up into view: the menu's own space is short on a phone.
          const button = e.currentTarget;
          if (!open) requestAnimationFrame(() => button.scrollIntoView({ block: "start" }));
        }} aria-expanded={collapsed ? undefined : open} aria-controls={collapsed ? undefined : `${id}-all`}
        title={collapsed ? name : undefined}
        className={cx(
          "relative flex h-11 w-full items-center gap-3 rounded-md text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          collapsed ? "justify-center px-0" : "px-3",
          current && !open ? "bg-sidebar-active text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white",
        )}>
        <Icon name="more" className="size-4 shrink-0 text-sidebar-ink/80" />
        <span className={collapsed ? "sr-only" : "flex-1 text-left"}>{name}</span>
        {rolled && (
          <span className={cx("rounded-full bg-accent text-xs font-semibold text-accent-ink tabular-nums",
            collapsed ? "absolute right-0.5 top-0.5 min-w-4 px-1 text-center leading-4" : "px-1.5 leading-5")}>
            {rolled}<span className="sr-only">{" "}{t("shell.waiting")}</span>
          </span>
        )}
        {!collapsed && <Icon name="chevron" className={cx("size-3.5 shrink-0 text-sidebar-ink/60", !open && "rotate-180")} />}
      </button>
      {!collapsed && <div id={`${id}-all`} hidden={!open} className="pt-1">{open && children}</div>}
    </div>
  );
}
