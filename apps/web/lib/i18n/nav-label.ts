/** A menu name in the person's language (brief 319). The names live in components/shell/nav-items.ts in English; the
 *  shell catalog has one `nav.*` message per name. A name a person typed themselves has no message and is shown as typed. */
import type { Translate } from "./locale";
import { shellCatalogs } from "./shell-catalog";

export const navMessageKey = (label: string): string => `nav.${label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "")}`;

export function navLabel(t: Translate, label: string): string {
  const key = navMessageKey(label);
  return shellCatalogs.en[key] === label ? t(key) : label;
}
