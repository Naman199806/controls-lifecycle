"use client";
/**
 * Sidebar sections that fold open (brief 162). Pure rules live in ./nav-items (unit-tested in nav-section.test.ts):
 * which section holds the page, persona defaults, the remembered open/shut map and the badge roll-up.
 *
 * - Expanded sidebar: a header button per section (chevron, aria-expanded, aria-controls) over its modules.
 * - Collapsed icon rail: one icon per section; clicking it opens a small flyout of that section's modules.
 * The open/shut map lives in localStorage (`rl.nav.sections`, try/catch) and is read after mount: the server render
 * and the first client render are shut, then the stored map applies with no animation.
 * Brief 221: the one section is "More tools", with the module map's names as sub-headings.
 */
import Link from "next/link";
import { Fragment, useCallback, useEffect, useId, useRef, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { badgeText } from "@/features/alerts/logic";
import { navKey } from "@/features/sidebar-prefs/logic";
import { Icon } from "./icons";
import {
  isSectionOpen, moduleHref, parseStoredSections, sectionBadge, SECTIONS_KEY,
  type BadgeCounts, type NavItem, type NavSection, type SectionKey, type StoredSections,
} from "./nav-items";

function readStored(): StoredSections | null {
  try { return parseStoredSections(window.localStorage.getItem(SECTIONS_KEY)); } catch { return null; }
}

function writeStored(v: StoredSections) {
  try { window.localStorage.setItem(SECTIONS_KEY, JSON.stringify(v)); } catch { /* blocked storage */ }
}

/**
 * Open/shut state for one sidebar. `folded` (phone More): every section shut except the current one, and toggles
 * there are not remembered. Folding the current section by hand lasts until the page changes.
 */
export function useSectionState(current: SectionKey | null, pathname: string | null, folded = false) {
  const [stored, setStored] = useState<StoredSections | null>(null);
  // phone More: what was opened by hand, for this page only (More opens folded again on the next page)
  const [local, setLocal] = useState<{ path: string | null; map: StoredSections }>({ path: null, map: {} });
  const [foldedHere, setFoldedHere] = useState<{ key: SectionKey; path: string | null } | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading browser storage after hydration
    if (!folded) setStored(readStored());
  }, [folded]);

  const here = foldedHere && foldedHere.path === pathname ? foldedHere.key : null;
  const localMap = local.path === pathname ? local.map : null;
  const isOpen = useCallback((key: SectionKey) => isSectionOpen(key, folded
    ? { current, stored: localMap, foldedHere: here }
    : { current, stored, foldedHere: here }), [current, stored, localMap, here, folded]);

  const toggle = useCallback((key: SectionKey) => {
    const open = !isOpen(key);
    if (key === current) setFoldedHere(open ? null : { key, path: pathname });
    if (folded) { setLocal((l) => ({ path: pathname, map: { ...(l.path === pathname ? l.map : {}), [key]: open } })); return; }
    const next = { ...(readStored() ?? stored ?? {}), [key]: open };
    writeStored(next);
    setStored(next);
  }, [isOpen, current, pathname, folded, stored]);

  return { isOpen, toggle };
}

export interface LinkProps {
  item: NavItem; activeKey: string | null; badges: BadgeCounts; lineId: string | null;
  onNavigate?: () => void; collapsed?: boolean;
}

/** Review: "4" / "50+" pending. Alerts: unread count. */
function itemBadge(item: NavItem, b: BadgeCounts): string | null {
  if (item.badge === "review") return b.review.count ? `${b.review.count}${b.review.more ? "+" : ""}` : null;
  if (item.badge === "alerts") return badgeText(b.alerts ?? 0);
  return null;
}

export function NavLink({ item, activeKey, badges, lineId, onNavigate, collapsed }: LinkProps) {
  const active = navKey(item) === activeKey;
  const locked = !!(item as { locked?: boolean }).locked;
  const badge = itemBadge(item, badges);
  return (
    <li>
      <Link href={moduleHref(item, lineId)} onClick={onNavigate} aria-current={active ? "page" : undefined}
        title={collapsed ? item.label : undefined}
        className={cx(
          "relative flex h-10 items-center gap-3 rounded-md text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          collapsed ? "justify-center px-0" : "px-3",
          active ? "bg-sidebar-active font-medium text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white",
        )}>
        {active && <span aria-hidden className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-accent" />}
        <Icon name={item.icon} className={cx("size-4 shrink-0", active ? "text-accent" : "text-sidebar-ink/80")} />
        <span className={collapsed ? "sr-only" : "flex-1 truncate"}>{item.label}</span>
        {locked && !collapsed && (
          <span title="Your plant admin keeps this for everyone"><Icon name="lock" className="size-3.5 text-sidebar-ink/60" /><span className="sr-only">, locked</span></span>
        )}
        {badge && (
          <span className={cx("rounded-full bg-accent text-xs font-semibold leading-5 text-accent-ink tabular-nums",
            collapsed ? "absolute right-0.5 top-0.5 min-w-4 px-1 text-center text-xs leading-4" : "px-1.5")}>
            {badge}<span className="sr-only">{item.badge === "review" ? " pending" : " unread"}</span>
          </span>
        )}
      </Link>
    </li>
  );
}

/** More tools is long: its pages keep the module map's names as plain sub-headings. */
export type MoreSection = NavSection & { groups?: { label: string; items: NavItem[] }[] };

function SectionLinks({ section, ...link }: Omit<LinkProps, "item"> & { section: MoreSection }) {
  const groups = section.groups ?? [{ label: "", items: section.items }];
  return groups.map((g) => (
    <Fragment key={g.label}>
      {g.label && <li role="presentation" className="px-3 pb-0.5 pt-2 text-xs text-sidebar-ink/60">{g.label}</li>}
      {g.items.map((item) => <NavLink key={navKey(item)} item={item} {...link} />)}
    </Fragment>
  ));
}

/** One section in the expanded sidebar: a header button that folds its modules open or shut. */
export function NavSectionBlock({ section, open, onToggle, current, ...link }: Omit<LinkProps, "item" | "collapsed"> & {
  section: MoreSection; open: boolean; onToggle: () => void; current: boolean;
}) {
  const id = useId();
  const rolled = open ? null : sectionBadge(section, link.badges);
  return (
    <div role="group" aria-labelledby={`${id}-h`} data-nav-section={section.key} data-open={open ? "true" : "false"}>
      <button id={`${id}-h`} type="button" onClick={onToggle} aria-expanded={open} aria-controls={`${id}-list`}
        className={cx(
          "flex h-9 w-full items-center gap-2 rounded-md px-3 text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
          current && !open ? "text-white" : "text-sidebar-ink/70 hover:text-white",
        )}>
        <span className="flex-1 text-left">{section.label}</span>
        {rolled && (
          <span className="rounded-full bg-accent px-1.5 text-xs font-semibold leading-5 tracking-normal text-accent-ink tabular-nums">
            {rolled}<span className="sr-only"> waiting</span>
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

/** Collapsed rail: one icon per section; the flyout lists its modules. Escape or a click outside closes it. */
export function RailSection({ section, current, open, onOpen, onClose, ...link }: Omit<LinkProps, "item" | "collapsed"> & {
  section: MoreSection; current: boolean; open: boolean; onOpen: () => void; onClose: () => void;
}) {
  const id = useId();
  const btn = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [top, setTop] = useState(0);
  const rolled = sectionBadge(section, link.badges);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { onClose(); btn.current?.focus(); } };
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!panel.current?.contains(t) && !btn.current?.contains(t)) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("pointerdown", onDown); };
  }, [open, onClose]);

  return (
    <li data-nav-section={section.key}>
      <button ref={btn} type="button" aria-expanded={open} aria-controls={`${id}-fly`} title={section.label}
        onClick={() => {
          if (open) { onClose(); return; }
          const r = btn.current?.getBoundingClientRect();
          setTop(Math.max(8, Math.min(r?.top ?? 0, window.innerHeight - 480)));
          onOpen();
        }}
        className={cx(
          "relative flex h-10 w-full items-center justify-center rounded-md transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-9",
          current || open ? "bg-sidebar-active text-white" : "text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white",
        )}>
        {current && <span aria-hidden className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-accent" />}
        <Icon name={section.icon} className={cx("size-4 shrink-0", current ? "text-accent" : "text-sidebar-ink/80")} />
        <span className="sr-only">{section.label}</span>
        {rolled && (
          <span className="absolute right-0.5 top-0.5 min-w-4 rounded-full bg-accent px-1 text-center text-xs font-semibold leading-4 text-accent-ink tabular-nums">
            {rolled}<span className="sr-only"> waiting</span>
          </span>
        )}
      </button>
      {open && (
        <div ref={panel} id={`${id}-fly`} role="group" aria-label={`${section.label} modules`} style={{ top }}
          className="fixed left-[4.5rem] z-50 max-h-[calc(100vh-1rem)] w-60 overflow-y-auto rounded-lg border border-white/10 bg-sidebar p-2 shadow-pop">
          <p className="px-3 pb-1 pt-1 text-xs font-semibold text-sidebar-ink/70">{section.label}</p>
          <ul className="space-y-0.5">
            <SectionLinks section={section} {...link} collapsed={false} onNavigate={() => { onClose(); link.onNavigate?.(); }} />
          </ul>
        </div>
      )}
    </li>
  );
}
