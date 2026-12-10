/**
 * The chain a record belongs to (brief 143): Plant › Line › Machine › Component, then the record. Every link goes up
 * the hierarchy. Missing levels are skipped, never shown as blanks. Pure: unit-tested.
 */
export interface Crumb { label: string; href?: string }
type Named = { id: string; name: string } | null | undefined;

const enc = encodeURIComponent;

export function chainCrumbs(c: { plant?: Named; line?: Named; machine?: Named; component?: Named }, tail: Crumb[]): Crumb[] {
  return [
    ...(c.plant ? [{ label: c.plant.name, href: `/plants/${enc(c.plant.id)}` }] : []),
    ...(c.line ? [{ label: c.line.name, href: `/lines/${enc(c.line.id)}` }] : []),
    ...(c.machine ? [{ label: c.machine.name, href: `/machines/${enc(c.machine.id)}` }] : []),
    ...(c.component ? [{ label: c.component.name, href: `/devices/${enc(c.component.id)}` }] : []),
    ...tail,
  ];
}
