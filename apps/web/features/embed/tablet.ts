/** This device as a CMMS tablet (brief 117): it keeps one line embed token so scanned machine labels open the embed
 *  panel instead of the floor app. Stored on this device only; "Forget" removes it. */
import { EMBED_TOKEN_RE, TABLET_KEY } from "./logic";

export function loadTabletToken(): string | null {
  try {
    const t = window.localStorage.getItem(TABLET_KEY);
    return t && EMBED_TOKEN_RE.test(t) ? t : null;
  } catch {
    return null;
  }
}

export function saveTabletToken(token: string | null): void {
  try {
    if (token && EMBED_TOKEN_RE.test(token)) window.localStorage.setItem(TABLET_KEY, token);
    else window.localStorage.removeItem(TABLET_KEY);
  } catch {
    /* private mode: the tablet simply opens the floor app */
  }
}
