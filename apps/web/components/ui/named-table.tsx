"use client";
/**
 * Brief 272: a table always has a name a screen reader can announce. Pass `caption`, `aria-label` or
 * `aria-labelledby` to choose it; otherwise the table is named after the closest heading above it (its section's
 * heading, or the page's h1), so a table under "Machines" is announced as "Machines, table".
 * The name is set after mount, on the element, so the server HTML is unchanged.
 */
import { useEffect, useRef, type ComponentProps } from "react";

const HEADING = "h1, h2, h3, h4, h5, h6, [role=heading]";
const clean = (s: string | null | undefined) => (s ?? "").replace(/\s+/g, " ").trim().slice(0, 80);

/** The text of the closest heading before `el` in the document: previous siblings first, then up a level. */
export function headingAbove(el: Element): string {
  for (let node: Element | null = el; node && node !== document.body; node = node.parentElement) {
    for (let sib = node.previousElementSibling; sib; sib = sib.previousElementSibling) {
      const own = sib.matches(HEADING) ? sib : Array.from(sib.querySelectorAll(HEADING)).pop();
      const text = clean(own?.textContent);
      if (text) return text;
    }
  }
  return clean(document.querySelector("h1")?.textContent);
}

export function NamedTable({ caption, ...rest }: ComponentProps<"table"> & { caption?: string }) {
  const ref = useRef<HTMLTableElement>(null);
  const named = !!(caption || rest["aria-label"] || rest["aria-labelledby"]);
  useEffect(() => {
    const el = ref.current;
    if (!el || named || el.querySelector(":scope > caption")) return;
    const name = headingAbove(el);
    if (name) el.setAttribute("aria-label", name);
  });
  return <table ref={ref} {...rest}>{caption && <caption className="sr-only">{caption}</caption>}{rest.children}</table>;
}
