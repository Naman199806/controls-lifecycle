/** Puts the labels of a picture where none covers another (brief 340): every child of `root` marked data-map-label is
 *  measured once and placed by the fixed priority; one with no room is hidden (the list still has it). Controls in the
 *  picture marked data-avoid are kept clear. */
import { placeLabels, type Box, type LabelItem } from "./focus";

/** Where a label belongs, in px of the picture: its bottom middle, or with `centred` its middle. */
export interface Anchor { x: number; y: number; centred?: boolean }

export function arrange(root: HTMLElement, anchorOf: (key: string) => Anchor | null, sizes: Map<string, { w: number; h: number }>,
  /** The picture's size when the caller already has it: reading it each frame makes the browser restyle the page. */
  frame = { width: root.clientWidth, height: root.clientHeight }, rungs?: ReadonlyArray<number>) {
  const elements = new Map<string, HTMLElement>();
  const items: LabelItem[] = [];
  for (const el of root.querySelectorAll<HTMLElement>(":scope > [data-map-label]")) {
    const key = el.dataset.mapLabel!;
    elements.set(key, el);
    const anchor = anchorOf(key);
    if (!anchor) continue;
    let size = sizes.get(key);
    if (!size?.w) sizes.set(key, (size = { w: el.offsetWidth, h: el.offsetHeight }));
    items.push({ key, ...size, x: anchor.x, y: anchor.centred ? anchor.y + size.h / 2 : anchor.y, priority: Number(el.dataset.priority) });
  }
  // Measured only where there is something to keep clear of: it makes the browser lay the page out.
  const avoid = [...(root.parentElement?.querySelectorAll("[data-avoid]") ?? [])];
  const origin = avoid.length ? root.getBoundingClientRect() : null;
  const keepClear: Box[] = avoid.map((el) => {
    const r = el.getBoundingClientRect();
    return { left: r.left - origin!.left, top: r.top - origin!.top, w: r.width, h: r.height };
  });
  const placed = placeLabels(items, frame, keepClear, rungs);
  for (const [key, el] of elements) {
    const at = placed.get(key);
    if (at) el.style.transform = `translate(${at.left}px, ${at.top}px)`;
    // Written only when it changes: each write makes the browser restyle the label.
    const visibility = at ? "visible" : "hidden";
    if (el.style.visibility !== visibility) el.style.visibility = visibility;
  }
}
