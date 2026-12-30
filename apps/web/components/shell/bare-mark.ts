/** Brief 324: how many bare pages are on screen, told to the body so globals.css can hide the app shell chrome.
 *  `data-bare-seen` stays: from then on the body attribute alone decides, and the server-render fallback is off. */
let shown = 0;
const listeners = new Set<() => void>();
const tell = () => { for (const l of listeners) l(); };

export const isBare = () => shown > 0;
export function subscribeBare(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function markBare(body: Pick<Element, "setAttribute" | "removeAttribute">): () => void {
  shown++;
  body.setAttribute("data-bare", "");
  body.setAttribute("data-bare-seen", "");
  tell();
  return () => { if (--shown === 0) body.removeAttribute("data-bare"); tell(); };
}
