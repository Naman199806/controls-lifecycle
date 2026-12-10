/**
 * Pilot focus sidebar (brief 141): one line, one problem, five things on screen. Pure data + matching so the shell
 * can use it and tests can check it. With focus on the sidebar shows FIVE items: Home (the line cockpit), Stops
 * (incidents and troubleshooting), Line main (brief 121), Results (the pilot against its baseline) and Review.
 * Everything the persona's normal sidebar has that is not one of the five sits under one "More" item. Nothing is
 * removed or disabled: every page still opens by URL and lights up the item (or More) that holds it.
 */
import { isActive, navGroups, type NavGroup, type NavItem, type PhoneItem } from "../../components/shell/nav-items";
import type { Persona } from "@/features/personas/logic";

export type FocusKey = "home" | "stops" | "line-main" | "results" | "review";

export interface FocusItem extends NavItem { key: FocusKey; hint: string }

/** Where Results points until brief 140's impact view lands: the current pilot results (Settings > Plan). */
export const RESULTS_HREF = "/settings/plan";
export const SETTINGS_HREF = "/settings/focus";

/** Line main of the pilot line, or the line list while no line is known. */
export function lineMainHref(lineId: string | null | undefined): string {
  return lineId ? `/lines/${encodeURIComponent(lineId)}/hub` : "/lines";
}

/** The five, in order. `lineId`: the pilot line (else the person's home line). */
export function focusItems(lineId: string | null | undefined): FocusItem[] {
  return [
    { key: "home", href: "/", label: "Home", icon: "home", hint: "This week against the baseline, open stops, what to fix first" },
    { key: "stops", href: "/incidents", label: "Stops", icon: "incidents", also: ["/my-work"], hint: "Stops on the line and how to fix them" },
    { key: "line-main", href: lineMainHref(lineId), label: "Line main", icon: "lines", hint: "Guides, SOPs and fixes everyone on the line can read" },
    { key: "results", href: RESULTS_HREF, label: "Results", icon: "reports", hint: "The pilot against its baseline" },
    { key: "review", href: "/review", label: "Review", icon: "review", badge: "review", also: ["/workspace"], hint: "What waits for a person to confirm" },
  ];
}

export interface FocusNav {
  /** The five. */
  items: FocusItem[];
  /** Everything else from this persona's sidebar, in its usual order, under one "More" item. */
  more: NavItem[];
}

const sameSection = (a: NavItem, b: NavItem) => a.href === b.href;

/** The focus sidebar for a persona. More keeps every item the normal sidebar would show (Settings included for admins). */
export function focusNav(persona: Persona | null | undefined, opts: { admin?: boolean | null; lineId?: string | null } = {}): FocusNav {
  const items = focusItems(opts.lineId);
  const all = navGroups(persona, { admin: opts.admin }).flatMap((g) => g.items);
  const more = all.filter((i) => !items.some((f) => sameSection(f, i)));
  return { items, more };
}

export type Sidebar = ({ mode: "focus" } & FocusNav) | { mode: "full"; groups: NavGroup[] };

/**
 * What the shell renders. Focus on: the five and More. Focus off, or not known yet (loading, no API answer): the
 * persona's usual sidebar, so nobody loses a menu item because a request failed.
 */
export function sidebarFor(enabled: boolean | null | undefined, persona: Persona | null | undefined,
  opts: { admin?: boolean | null; lineId?: string | null } = {}): Sidebar {
  if (enabled === true) return { mode: "focus", ...focusNav(persona, opts) };
  return { mode: "full", groups: navGroups(persona, { admin: opts.admin }) };
}

export type FocusHit = { kind: "item"; item: FocusItem } | { kind: "more"; item: NavItem } | null;

/**
 * Which part of the focus sidebar a path belongs to: one of the five first, else the More item holding it, else
 * null (chrome-free pages such as sign-in). The shell opens More when the path is inside it.
 */
export function focusActive(nav: FocusNav, pathname: string | null | undefined): FocusHit {
  const item = nav.items.find((i) => isActive(i, pathname));
  if (item) return { kind: "item", item };
  const inMore = nav.more.find((i) => isActive(i, pathname));
  return inMore ? { kind: "more", item: inMore } : null;
}

/** Phone bar in focus: Home, Stops, Line main, Search, More (More opens the drawer with the five and More). */
export function focusPhoneBar(lineId: string | null | undefined): PhoneItem[] {
  return [
    { label: "Home", icon: "home", href: "/" },
    { label: "Stops", icon: "incidents", href: "/incidents" },
    { label: "Line main", icon: "lines", href: lineMainHref(lineId) },
    { label: "Search", icon: "search", action: "search" },
    { label: "More", icon: "more", action: "more" },
  ];
}

/** The line the focus screens are about: the pilot line, else the person's home line. */
export function focusLine(pilotLineId: string | null | undefined, homeLineId: string | null | undefined): string | null {
  return pilotLineId ?? homeLineId ?? null;
}
