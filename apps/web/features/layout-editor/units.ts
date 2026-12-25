/**
 * Brief 349: the lengths a person reads and types. Metres by default, feet and inches by the person's setting; the drawing
 * stays in millimetres. A typed unit ("8 ft", "7' 10") wins over the setting.
 */
export type Unit = "m" | "ft";

const MM = { m: 1000, cm: 10, mm: 1, ft: 304.8, in: 25.4 };
const tidy = (v: number) => Math.round(v * 1000) / 1000;
const NUM = String.raw`(\d+(?:\.\d+)?|\.\d+)`;
const FEET = new RegExp(`^${NUM}\\s*(?:'|ft|feet|foot)\\s*(?:${NUM}\\s*(?:"|in|inch|inches)?)?$`);
const ONE = new RegExp(`^${NUM}\\s*(mm|cm|m|metres?|meters?|"|in|inch|inches)?$`);

/** Millimetres, or null when the text is not a length. */
export function parseLength(text: string, unit: Unit): number | null {
  const t = text.trim().toLowerCase().replace(/(\d),(\d)/g, "$1.$2").replace(/[′’]/g, "'").replace(/[″”]|''/g, '"');
  const feet = FEET.exec(t);
  if (feet) return tidy(Number(feet[1]) * MM.ft + Number(feet[2] ?? 0) * MM.in);
  const one = ONE.exec(t);
  if (!one) return null;
  const u = one[2];
  const mm = u === undefined ? MM[unit] : u === "mm" ? MM.mm : u === "cm" ? MM.cm : u.startsWith("m") ? MM.m : MM.in;
  return tidy(Number(one[1]) * mm);
}

export function formatLength(mm: number, unit: Unit): string {
  if (unit === "m") return `${Math.round(mm / 10) / 100} m`;
  const inches = Math.round(mm / MM.in), ft = Math.trunc(inches / 12), rest = inches - ft * 12;
  return !ft ? `${rest}″` : rest ? `${ft}′ ${rest}″` : `${ft}′`;
}

/** Snap steps in millimetres, off first. The same position in either list is "about as fine". */
export const grids = (unit: Unit): number[] => (unit === "m" ? [0, 50, 100, 250, 500, 1000] : [0, 25.4, 76.2, 152.4, 304.8, 914.4]);
