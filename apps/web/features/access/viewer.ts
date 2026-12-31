/**
 * The one copy of the viewer's access in this browser (briefs 239 and 386): the page guard and the parts that ask
 * `useMayRead` share it. The server is asked once for each page a person opens, so a role that changed while they work
 * is followed at the next page without a reload.
 */
import { getAccess } from "./api";
import { createViewCache } from "./view-cache";

export const cache = createViewCache(getAccess, () => (typeof window === "undefined" ? null : window.sessionStorage));
export const viewFor = cache.forPage;
