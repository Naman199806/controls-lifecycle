/** Brief 324: how many bare pages are on screen, told to the body so globals.css can hide the app shell chrome.
 *  `data-bare-seen` stays: from then on the body attribute alone decides, and the server-render fallback is off. */
let shown = 0;

export function markBare(body: Pick<Element, "setAttribute" | "removeAttribute">): () => void {
  shown++;
  body.setAttribute("data-bare", "");
  body.setAttribute("data-bare-seen", "");
  return () => { if (--shown === 0) body.removeAttribute("data-bare"); };
}
