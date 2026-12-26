/** Pure: which area a page is showing (brief 346). The server's rule (rules.line_areas): a machine belongs to the
 *  approved area that lists it; every other machine, and a row with no machine, is "not in an area". */

export interface AreaChoice { id: string; name: string; machine_ids: string[] }
export interface AreaFilterData {
  offered: boolean;
  total: number;
  areas: AreaChoice[];
  not_in_area: string[];
  since: string | null;
  my_area: string | null;
}
export interface AreaScope {
  id: string;
  /** Empty for "not in an area": the screen words it in the person's language. */
  name: string;
  count: number;
  total: number;
  holds: (machineId: string | null | undefined) => boolean;
}

export const NONE = "none";
/** `?area=all`: the whole line, although "my area" is set. */
export const WHOLE = "all";
export const NOTHING: AreaFilterData = { offered: false, total: 0, areas: [], not_in_area: [], since: null, my_area: null };

export function chosen(data: AreaFilterData, param: string | null): AreaScope | null {
  const id = param ?? data.my_area;
  if (!data.offered || !id || id === WHOLE) return null;
  const listed = new Set(data.areas.flatMap((a) => a.machine_ids));
  if (id === NONE) {
    return { id, name: "", count: data.not_in_area.length, total: data.total, holds: (m) => !m || !listed.has(m) };
  }
  const area = data.areas.find((a) => a.id === id);
  if (!area) return null;
  const mine = new Set(area.machine_ids);
  return { id, name: area.name, count: mine.size, total: data.total, holds: (m) => !!m && mine.has(m) };
}

/** The same page with another choice; null drops it from the address. */
export function pathWithArea(pathname: string, search: string, area: string | null): string {
  const q = new URLSearchParams(search);
  if (area) q.set("area", area); else q.delete("area");
  const s = q.toString();
  return s ? `${pathname}?${s}` : pathname;
}

export function sinceDay(since: string | null, tag: string): string {
  return since ? new Date(since).toLocaleDateString(tag, { dateStyle: "medium" }) : "";
}
