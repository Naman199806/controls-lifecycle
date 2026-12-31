"use client";
/**
 * Context bar (brief 103): where am I. On plant, line and machine pages it is a switcher trail
 * Company › Plant ▾ › Department ▾ › Line ▾ › Machine ▾ (each level links to its hub, or is plain text when you
 * can't open it; the chevron jumps to a sibling, keeping the section you are in). Elsewhere it is Company › page. It replaces the ad hoc page breadcrumbs
 * on those pages (the shell hides them), and remembers the last line for the Lines menu item.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Menu, type MenuItem } from "@/components/ui/menu";
import { cx } from "@/components/ui/primitives";
import { buildCrumbs, CRUMB_KEY, departmentsOf, lineDepartment, type Crumb } from "@/features/breadcrumbs/logic";
import { getOrg } from "@/features/org/api";
import type { Department } from "@/features/org/types";
import { getLine, getMachine, getPlant, listLines, listMachines, listPlants } from "@/features/plants/api";
import { useCanOpen } from "@/features/sidebar-prefs/access";
import { useTenant } from "@/features/tenants/tenant-provider";
import { navLabel } from "@/lib/i18n/nav-label";
import { useShellT } from "@/lib/i18n/shell";
import type { Line, Machine, Plant } from "@/lib/types";
import { tabCrumb } from "./breadcrumbs";
import { routeContext, siblingHref, type ContextRef } from "./context";
import { sectionItem } from "./nav-items";
import { NewTicketButton } from "./new-ticket-button";
import { useShell } from "./shell-state";

export interface Trail {
  plant: Plant; plants: Plant[];
  department: Department | null; departments: Department[];
  line: Line | null; lines: Line[];
  machine: Machine | null; machines: Machine[];
}

const enc = encodeURIComponent;
const cache = new Map<string, { at: number; p: Promise<Trail> }>();

/** No org (not set up, or not readable): the trail simply has no department level. */
const loadDepartments = (): Promise<Department[]> => getOrg().then((o) => o.departments, () => []);

async function loadTrail(ref: NonNullable<ContextRef>): Promise<Trail> {
  const all = await loadDepartments();
  const own = ref.kind === "department" ? all.find((d) => d.id === ref.id || d.key === ref.id) ?? null : null;
  if (ref.kind === "department" && !own) throw new Error("unknown department");
  const machine = ref.kind === "machine" ? await getMachine(ref.id) : null;
  const line = ref.kind === "line" ? await getLine(ref.id) : machine ? await getLine(machine.line_id) : null;
  const plantId = ref.kind === "plant" ? ref.id : line?.plant_id ?? own?.plant_id ?? (await listPlants())[0]?.id;
  const plant = await getPlant(plantId!);
  const [plants, lines, machines] = await Promise.all([
    listPlants().catch(() => [plant]),
    listLines(plant.id).catch(() => (line ? [line] : [])),
    line ? listMachines(line.id).catch(() => (machine ? [machine] : [])) : Promise.resolve([] as Machine[]),
  ]);
  return { plant, plants, department: own ?? (line ? lineDepartment(all, plant.id) : null), departments: departmentsOf(all, plant.id), line, lines, machine, machines };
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

function SwitcherTrail({ trail, pathname, kind }: { trail: Trail; pathname: string; kind: NonNullable<ContextRef>["kind"] }) {
  const { plant, plants, department, departments, line, lines, machine, machines } = trail;
  const company = useCompanyName();
  const can = useCanOpen();
  const plantItems: MenuItem[] = [
    ...plants.map((p) => ({ label: p.name, href: kind === "plant" && pathname.startsWith("/plants/") ? siblingHref(pathname, "plant", plant.id, p.id) : `/plants/${enc(p.id)}`, current: p.id === plant.id })),
    { separator: true }, { label: "All plants", href: "/plants" },
  ];
  const departmentItems: MenuItem[] = [
    ...departments.map((d) => ({ label: d.name, href: `/departments/${enc(d.id)}`, current: d.id === department?.id })),
    { separator: true }, { label: "All departments", href: "/departments" },
  ];
  const lineItems: MenuItem[] = [
    ...lines.map((l) => ({ label: l.name, href: kind === "line" && line ? siblingHref(pathname, "line", line.id, l.id) : `/lines/${enc(l.id)}`, current: l.id === line?.id })),
    ...(lines.length ? [{ separator: true } as const] : []), { label: "All lines", href: "/lines" },
  ];
  const machineItems: MenuItem[] = machines.map((m) => ({
    label: m.name, href: kind === "machine" && machine ? siblingHref(pathname, "machine", machine.id, m.id) : `/machines/${enc(m.id)}`, current: m.id === machine?.id,
  }));
  const tab = machine ? tabCrumb("machine", machine.id, pathname, line?.id) : line ? tabCrumb("line", line.id, pathname) : null;
  const crumbs = buildCrumbs({ company, plant, department, line, machine, tab }, can);
  // The switcher of a level: none where the person can't open the level (its siblings are the same kind of page).
  const switcher = (c: Crumb) => {
    if (!c.href) return null;
    if (c.level === "plant") return <Menu label="Switch plant" heading="Plants" items={plantItems} buttonClassName={CHEV} />;
    if (c.level === "department") return <Menu label="Switch department" heading="Departments" items={departmentItems} buttonClassName={CHEV} />;
    if (c.level === "line") return <Menu label="Switch line" heading="Lines" items={lineItems} buttonClassName={CHEV} />;
    if (c.level === "machine") return <Menu label="Switch machine" heading="Machines" items={machineItems} buttonClassName={CHEV} />;
    return null;
  };
  const chooser = "h-8 px-1.5 text-ink-muted hover:bg-surface-sunken hover:text-ink";
  return (
    <nav aria-label="Breadcrumb">
      <ol className="flex items-center whitespace-nowrap text-ink-muted">
        {crumbs.map((c, i) => (
          <li key={c.level} className="flex items-center" data-crumb={c.level}>
            {i > 0 && <Sep />}
            <Level crumb={c} />
            {switcher(c)}
          </li>
        ))}
        {!line && can(CRUMB_KEY.line) && (
          <li className="flex items-center"><Sep />
            <Menu label="Choose a line" heading="Lines" items={lineItems} buttonLabel={<span className="text-sm">Choose a line</span>} buttonClassName={chooser} />
          </li>
        )}
        {line && !machine && machines.length > 0 && can(CRUMB_KEY.machine) && (
          <li className="flex items-center"><Sep />
            <Menu label="Choose a machine" heading="Machines" items={machineItems} buttonLabel={<span className="text-sm">Machines</span>} buttonClassName={chooser} />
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

/** A level: a link, or plain text when the person can't open it. */
function Level({ crumb }: { crumb: Crumb }) {
  const current = crumb.current ? "location" as const : undefined;
  if (!crumb.href) return <span className={cx("max-w-[14rem] truncate px-1.5 py-1 text-sm", crumb.current && "font-medium text-ink")} aria-current={current}>{crumb.label}</span>;
  return <Link href={crumb.href} className={cx(SEG, crumb.current && "font-medium text-ink")} aria-current={current}>{crumb.label}</Link>;
}

const useCompanyName = () => useTenant().active?.name ?? "Company";

/** Off the plant hierarchy: "Company › Page" (and a shortcut back to the last line). */
function PlainTrail({ pathname, lastLine }: { pathname: string; lastLine: string | null }) {
  const company = useCompanyName();
  const can = useCanOpen();
  const { t } = useShellT();
  const item = sectionItem(pathname);
  if (!item) return null;
  const onLines = pathname.startsWith("/lines");
  const [top] = buildCrumbs({ company }, can);
  return (
    <div className="flex items-center gap-1 whitespace-nowrap text-sm text-ink-muted" aria-label="Location">
      {item.key !== "company" && <><Level crumb={{ ...top, current: false }} /><Sep /></>}
      {item.key === "home"
        ? <span className="px-1.5 py-1 font-medium text-ink" aria-current="location">{navLabel(t, "Home")}</span>
        : <Link href={onLines ? "/lines" : item.href} className={cx(SEG, "font-medium text-ink")}>{onLines ? "All lines" : navLabel(t, item.label)}</Link>}
      {lastLine && !onLines && (
        <Link href={`/lines/${enc(lastLine)}`} className="ml-3 hidden rounded-md px-1.5 py-1 text-xs text-ink-muted hover:bg-surface-sunken hover:text-ink sm:inline">
          Back to my line
        </Link>
      )}
    </div>
  );
}
