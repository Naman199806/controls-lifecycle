/**
 * A picture of the app area for a papercut (brief 264), taken in the browser with no library: the page is copied,
 * every input is replaced by a grey block (typed values never reach the picture), styles are inlined, and the copy is
 * drawn through an SVG onto a canvas. Best effort: any failure returns null and the papercut is sent without one.
 */
import { canScreenshot, MASK_SELECTOR } from "./logic";

const MAX_NODES = 2500;
const MAX_WIDTH = 1000;
const MAX_CHARS = 380_000;
const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "IFRAME", "VIDEO", "AUDIO", "CANVAS", "OBJECT", "EMBED", "LINK", "META"]);

const px = (n: number) => `${Math.max(0, Math.round(n))}px`;

/** Copy `src` into a detached tree: computed styles inlined, inputs masked, anything that could not draw dropped. */
export function cloneMasked(src: Element, budget = { left: MAX_NODES }): Element | null {
  if (SKIP.has(src.tagName) || src.closest("[data-shell-chrome]")) return null;
  if (budget.left-- <= 0) return null;
  const masked = src.matches(MASK_SELECTOR);
  const out = document.createElement(masked ? "div" : src.tagName.toLowerCase()) as HTMLElement;
  const cs = getComputedStyle(src);
  if (masked) {
    const r = src.getBoundingClientRect();
    out.setAttribute("style", `width:${px(r.width)};height:${px(r.height)};background:#d4d4d8;border-radius:4px;display:inline-block`);
    return out;
  }
  let css = "";
  for (let i = 0; i < cs.length; i++) css += `${cs[i]}:${cs.getPropertyValue(cs[i])};`;
  out.setAttribute("style", css);
  if (src instanceof HTMLImageElement) { out.setAttribute("alt", ""); return out; }   // pictures from other places would taint the canvas
  if (src instanceof SVGElement) return src.cloneNode(true) as Element;
  for (const n of Array.from(src.childNodes)) {
    if (n.nodeType === Node.TEXT_NODE) out.appendChild(document.createTextNode(n.textContent ?? ""));
    else if (n.nodeType === Node.ELEMENT_NODE) {
      const c = cloneMasked(n as Element, budget);
      if (c) out.appendChild(c);
    }
  }
  return out;
}

export function screenshotSvg(root: Element, width: number, height: number): string {
  const copy = cloneMasked(root);
  const body = copy ? new XMLSerializer().serializeToString(copy) : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><foreignObject width="100%" height="100%"><div xmlns="http://www.w3.org/1999/xhtml">${body}</div></foreignObject></svg>`;
}

/** The main area of the page as a small JPEG data URL, or null (no picture on a customer-data page, or on any failure). */
export async function captureAppArea(pathname: string): Promise<string | null> {
  if (typeof document === "undefined" || !canScreenshot(pathname)) return null;
  try {
    const root = document.querySelector("main") ?? document.body;
    const rect = root.getBoundingClientRect();
    const w = Math.max(1, Math.round(Math.min(rect.width, window.innerWidth)));
    const h = Math.max(1, Math.round(Math.min(rect.height, window.innerHeight)));
    const svg = screenshotSvg(root, w, h);
    const img = new Image();
    img.decoding = "async";
    await new Promise<void>((ok, fail) => {
      img.onload = () => ok();
      img.onerror = () => fail(new Error("not drawable"));
      img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    });
    const scale = Math.min(1, MAX_WIDTH / w);
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    for (const q of [0.6, 0.45, 0.3]) {
      const url = canvas.toDataURL("image/jpeg", q);
      if (url.length <= MAX_CHARS) return url;
    }
    return null;
  } catch {
    return null;
  }
}
