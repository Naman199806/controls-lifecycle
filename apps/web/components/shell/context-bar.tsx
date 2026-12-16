"use client";
/**
 * Context bar (brief 103): where am I. On plant, line and machine pages it is a switcher trail
 * Plant ▾ › Line ▾ › Machine ▾ (each segment links to its hub; the chevron jumps to a sibling, keeping the
 * section you are in). Elsewhere it names the menu group and page. It replaces the ad hoc page breadcrumbs
 * on those pages (the shell hides them), and remembers the last line for the Lines menu item.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Menu, type MenuItem } from "@/components/ui/menu";
import { cx } from "@/components/ui/primitives";
import { getLine, getMachine, getPlant, listLines, listMachines, listPlants } from "@/features/plants/api";
import type { Line, Machine, Plant } from "@/lib/types";
import { tabCrumb } from "./breadcrumbs";
import { routeContext, siblingHref, type ContextRef } from "./context";
import { activeItem, NAV_GROUPS } from "./nav-items";
import { NewTicketButton } from "./new-ticket-button";
import { useShell } from "./shell-state";

export interface Trail {
  plant: Plant; plants: Plant[];
  line: Line | null; lines: Line[];
  machine: Machine | null; machines: Machine[];
}

const enc = encodeURIComponent;
const cache = new Map<string, { at: number; p: Promise<Trail> }>();

async function loadTrail(ref: NonNullable<ContextRef>): Promise<Trail> {
  const machine = ref.kind === "machine" ? await getMachine(ref.id) : null;
  const line = ref.kind === "line" ? await getLine(ref.id) : machine ? await getLine(machine.line_id) : null;
  const plant = await getPlant(ref.kind === "plant" ? ref.id : line!.plant_id);
  const [plants, lines, machines] = await Promise.all([
    listPlants().catch(() => [plant]),
    listLines(plant.id).catch(() => (line ? [line] : [])),
    line ? listMachines(line.id).catch(() => (machine ? [machine] : [])) : Promise.resolve([] as Machine[]),
  ]);
  return { plant, plants, line, lines, machine, machines };
}

function trailFor(ref: NonNullable<ContextRef>): Promise<Trail> {
  const key = `${ref.kind}:${ref.id}`;
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < 30_000) return hit.p;
  const p = loadTrail(ref);
  cache.set(key, { at: Date.now(), p });
  p.catch(() => cache.delete(key));
  return p;
}

export function useRouteContext(): ContextRef {
  const pathname = usePathname();
  // Query string read from location: useSearchParams would force every page into a Suspense boundary.
  const [search, setSearch] = useState("");
  // eslint-disable-next-line react-hooks/set-state-in-effect -- the query string is only known in the browser
  useEffect(() => { setSearch(window.location.search); }, [pathname]);
  return routeContext(pathname, search);
}

export function useTrail(ref: ContextRef): { trail: Trail | null; loading: boolean } {
  const key = ref ? `${ref.kind}:${ref.id}` : null;
  const [state, setState] = useState<{ key: string | null; trail: Trail | null; done: boolean }>({ key: null, trail: null, done: true });
  useEffect(() => {
    if (!ref) return;
    let live = true;
    trailFor(ref).then((t) => { if (live) setState({ key, trail: t, done: true }); }, () => { if (live) setState({ key, trail: null, done: true }); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on kind:id
  }, [key]);
  const current = state.key === key;
  return { trail: current ? state.trail : null, loading: !!ref && !current };
}

const SEG = "max-w-[14rem] truncate rounded-md px-1.5 py-1 text-sm hover:bg-surface-sunken hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent";
const CHEV = "h-8 w-7 text-ink-muted hover:bg-surface-sunken hover:text-ink";

export function ContextBar() {
  const pathname = usePathname() ?? "/";
  const ref = useRouteContext();
  const { trail, loading } = useTrail(ref);
  const { rememberLine, setSearchOpen, lastLine } = useShell();

  useEffect(() => {
    if (trail?.line) rememberLine(trail.line.id);
  }, [trail?.line, rememberLine]);

  return (
    <div data-shell-chrome data-context-trail={ref ? "" : undefined} className="sticky top-14 z-20 border-b border-line bg-surface/95 backdrop-blur md:top-0">
      <div className="mx-auto flex h-12 w-full max-w-[1400px] items-center gap-3 px-4 md:px-8">
        <div className="min-w-0 flex-1 overflow-x-auto overflow-y-hidden">
          {ref ? (
            loading ? <span className="inline-block h-4 w-64 rounded bg-surface-sunken" aria-label="Loading location" />
              : trail ? <SwitcherTrail trail={trail} pathname={pathname} kind={ref.kind} /> : <PlainTrail pathname={pathname} lastLine={lastLine} />
          ) : <PlainTrail pathname={pathname} lastLine={lastLine} />}
        </div>
        <button type="button" onClick={() => setSearchOpen(true)}
          className="hidden h-9 shrink-0 items-center gap-2 rounded-md border border-line bg-surface px-3 text-sm text-ink-muted shadow-card hover:border-line-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:inline-flex">
          <svg viewBox="0 0 16 16" aria-hidden className="size-4" fill="none" stroke="currentColor" strokeWidth={1.4} strokeLinecap="round"><path d="M7 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM14 14l-3.5-3.5" /></svg>
          <span>Search</span>
          <kbd className="rounded border border-line bg-surface-sunken px-1.5 font-sans text-xs text-ink-muted" aria-label="Control K">Ctrl K</kbd>
        </button>
        <NewTicketButton className="hidden md:inline-flex" />
      </div>
    </div>
  );
}

function Sep() {
  return <span aria-hidden className="px-0.5 text-ink-faint">›</span>;
}

function SwitcherTrail({ trail, pathname, kind }: { trail: Trail; pathname: string; kind: "plant" | "line" | "machine" }) {
  const { plant, plants, line, lines, machine, machines } = trail;
  const plantItems: MenuItem[] = [
    ...plants.map((p) => ({ label: p.name, href: kind === "plant" ? siblingHref(pathname, "plant", plant.id, p.id) : `/plants/${enc(p.id)}`, current: p.id === plant.id })),
    { separator: true }, { label: "All plants", href: "/plants" },
  ];
  const lineItems: MenuItem[] = [
    ...lines.map((l) => ({ label: l.name, href: kind === "line" && line ? siblingHref(pathname, "line", line.id, l.id) : `/lines/${enc(l.id)}`, current: l.id === line?.id })),
    ...(lines.length ? [{ separator: true } as const] : []), { label: "All lines", href: "/lines" },
  ];
  const machineItems: MenuItem[] = machines.map((m) => ({
    label: m.name, href: kind === "machine" && machine ? siblingHref(pathname, "machine", machine.id, m.id) : `/machines/${enc(m.id)}`, current: m.id === machine?.id,
  }));
  const tab = machine ? tabCrumb("machine", machine.id, pathname, line?.id) : line ? tabCrumb("line", line.id, pathname) : null;
  const deepest = tab ? "tab" : machine ? "machine" : line ? "line" : "plant";
  return (
    <nav aria-label="Breadcrumb">
      <ol className="flex items-center whitespace-nowrap text-ink-muted">
        <li className="flex items-center">
          <Link href={`/plants/${enc(plant.id)}`} className={cx(SEG, deepest === "plant" && "font-medium text-ink")} aria-current={deepest === "plant" ? "location" : undefined}>{plant.name}</Link>
          <Menu label="Switch plant" heading="Plants" items={plantItems} buttonClassName={CHEV} />
        </li>
        <li className="flex items-center"><Sep />
          {line
            ? <Link href={`/lines/${enc(line.id)}`} className={cx(SEG, deepest === "line" && "font-medium text-ink")} aria-current={deepest === "line" ? "location" : undefined}>{line.name}</Link>
            : null}
          <Menu label={line ? "Switch line" : "Choose a line"} heading="Lines" items={lineItems}
            buttonLabel={line ? undefined : <span className="text-sm">Choose a line</span>} buttonClassName={line ? CHEV : "h-8 px-1.5 text-ink-muted hover:bg-surface-sunken hover:text-ink"} />
        </li>
        {line && machines.length > 0 && (
          <li className="flex items-center"><Sep />
            {machine
              ? <Link href={`/machines/${enc(machine.id)}`} className={cx(SEG, deepest === "machine" ? "font-medium text-ink" : "")} aria-current={deepest === "machine" ? "location" : undefined}>{machine.name}</Link>
              : null}
            <Menu label={machine ? "Switch machine" : "Choose a machine"} heading="Machines" items={machineItems}
              buttonLabel={machine ? undefined : <span className="text-sm">Machines</span>} buttonClassName={machine ? CHEV : "h-8 px-1.5 text-ink-muted hover:bg-surface-sunken hover:text-ink"} />
          </li>
        )}
        {tab && (
          <li className="flex items-center"><Sep />
            <span className="px-1.5 py-1 text-sm font-medium text-ink" aria-current="location">{tab}</span>
          </li>
        )}
        {line && kind === "machine" && (
          <li className="ml-3 hidden items-center sm:flex">
            <Link href={`/lines/${enc(line.id)}`} className="rounded-md px-1.5 py-1 text-xs text-ink-muted hover:bg-surface-sunken hover:text-ink">Back to my line</Link>
          </li>
        )}
      </ol>
    </nav>
  );
}

/** Off the plant hierarchy: "Group › Page" (and a shortcut back to the last line). */
function PlainTrail({ pathname, lastLine }: { pathname: string; lastLine: string | null }) {
  const item = activeItem(pathname);
  if (!item) return null;
  const group = NAV_GROUPS.find((g) => g.items.includes(item))!;
  const onLines = item.href === "/lines";
  return (
    <div className="flex items-center gap-1 whitespace-nowrap text-sm text-ink-muted" aria-label="Location">
      <span>{group.label}</span><Sep />
      <Link href={item.href === "/lines" ? "/lines" : item.href} className={cx(SEG, "font-medium text-ink")}>{onLines && pathname.startsWith("/lines") ? "All lines" : item.label}</Link>
      {lastLine && !onLines && (
        <Link href={`/lines/${enc(lastLine)}`} className="ml-3 hidden rounded-md px-1.5 py-1 text-xs text-ink-muted hover:bg-surface-sunken hover:text-ink sm:inline">
          Back to my line
        </Link>
      )}
    </div>
  );
}
