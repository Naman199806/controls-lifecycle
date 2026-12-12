/** Open the page of a record the user just created.
 *
 *  A full page load, not router.push: on the Netlify host Next's in-app fetch for a brand-new dynamic id was aborted,
 *  leaving the URL changed, the old page showing and the button stuck busy (migration "Start project", 11 Dec 2026).
 *  Use this for every "create, then go to it" flow. Ordinary links to existing pages stay <Link>/router.push.
 *  `href` must be a same-origin path ("/incidents/inc-1"); anything else is refused. */
export function safeCreatedHref(href: string): string | null {
  return /^\/(?![/\\])/.test(href) ? href : null;
}

export function openCreated(href: string): void {
  const safe = safeCreatedHref(href);
  if (!safe) throw new Error(`openCreated: not a same-origin path: ${href}`);
  window.location.assign(safe);
}
